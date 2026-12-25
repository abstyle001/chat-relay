"""Read one explicitly selected transcript. Never enumerate candidate conversations."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import uuid


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def parse_json(raw):
    try:
        return json.loads(raw)
    except (UnicodeError, ValueError) as e:
        raise ValueError("无法解析 UTF-8 JSON，检查输入格式。") from e


def read_input(path):
    if path == "-":
        return sys.stdin.buffer.read().decode("utf-8-sig")
    return Path(path).expanduser().read_bytes().decode("utf-8-sig")


def thread_id(value):
    try:
        return str(uuid.UUID(value or ""))
    except ValueError:
        raise ValueError("缺少有效的会话 UUID。请指定准确的日志文件，不能猜测最近会话。")


def locate(args):
    """Resolve the current Codex thread by exact ID or a named source file."""
    kind, path = args.source, args.input
    if kind == "summary":
        check(not path, "仅摘要模式不接受原文文件。")
        return None
    if path:
        check(path != "-" or kind == "generic", "只有通用消息列表可以从标准输入读取。")
        return path
    check(kind == "codex", "必须提供 --input 指向明确选中的文件。")
    sid = thread_id(args.thread or os.getenv("CODEX_THREAD_ID"))
    root = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
    exact = "rollout-*-" + sid + ".jsonl"
    matches = [p for folder, pattern in ((root / "sessions", "*/*/*/" + exact),
                                        (root / "archived_sessions", exact))
               for p in folder.glob(pattern) if p.is_file() and not p.is_symlink()]
    check(len(matches) == 1, "无法唯一定位当前 Codex 日志，请提供明确路径或导出的对话。")
    return str(matches[0])


WRAPPER = re.compile(
    r"^<(?:environment_context|permissions|turn_aborted|collaboration_mode|subagent_notification|"
    r"user_instructions|app-context|system-reminder|local-command-caveat|local-command-stdout|"
    r"command-name|task-notification|skills_instructions|skill|skills|memories|INSTRUCTIONS|"
    r"tool_result|system_instruction|context|ide_opened_file|ide_selection)(?:\s|>)")
CHOICE = re.compile(r"^<send_user_message_question_reply>\s*(.*?)\s*</send_user_message_question_reply>$", re.S)


def user_text(value):
    s = value.strip()
    if WRAPPER.match(s) or s.startswith(("# AGENTS.md instructions for ", "[Request interrupted by user")):
        return ""
    if s.startswith("<send_user_message_question_reply>"):
        m = CHOICE.match(s)
        if not m:
            return ""
        pairs = parse_json(m[1])
        return "\n\n".join("问题：" + str(p.get("question", "")) + "\n回答：" + p["answer"]
                          for p in pairs if isinstance(p, dict) and isinstance(p.get("answer"), str))
    return value


def decode(kind, obj, warnings):
    if kind == "generic":
        role = obj.get("role")
        if role in ("system", "developer", "tool", "function"):
            return
        check(role in ("user", "assistant") and isinstance(obj.get("content"), str),
              "通用输入需要 role 为 user 或 assistant 且 content 为纯文本。")
        return role, obj["content"], obj.get("id")
    if kind == "codex":
        if obj.get("type") in ("compacted", "context_compaction"):
            warnings.add("检测到上下文压缩，历史范围以原日志为准")
        p = obj.get("payload")
        if obj.get("type") != "response_item" or not isinstance(p, dict) or p.get("type") != "message":
            return
        role = p.get("role")
        if role == "assistant" and p.get("phase") not in ("final_answer", None):
            return
        if role == "assistant" and p.get("phase") is None:
            warnings.add("旧日志未区分正式答复与进度消息")
        allowed = "input_text" if role == "user" else "output_text"
        ident = p.get("id")
    else:
        if obj.get("isCompactSummary"):
            warnings.add("原日志含压缩摘要，已跳过摘要包装")
            return
        if obj.get("isMeta") or obj.get("isSidechain") or obj.get("toolUseResult") is not None:
            return
        p = obj.get("message")
        if not isinstance(p, dict) or obj.get("type") != p.get("role"):
            return
        role, allowed, ident = p.get("role"), "text", obj.get("uuid")
    if role not in ("user", "assistant"):
        return
    blocks = p.get("content")
    if kind == "claude" and isinstance(blocks, str):
        blocks = [{"type": "text", "text": blocks}]
    if not isinstance(blocks, list):
        warnings.add("发现无法解析的消息结构")
        return
    texts = []
    for b in blocks:
        if not isinstance(b, dict):
            continue
        if b.get("type") in ("input_image", "image", "document", "input_audio", "input_file"):
            warnings.add("不含附件、图像或音频")
        if b.get("type") != allowed or not isinstance(b.get("text"), str):
            continue
        val = user_text(b["text"]) if role == "user" else b["text"]
        if val.strip():
            texts.append(val)
    if texts:
        return role, "\n".join(texts), ident


def records(kind, path, warnings):
    if kind == "generic":
        raw = read_input(path).strip()
        if raw.startswith("["):
            yield from parse_json(raw)
        else:
            for line in raw.split("\n"):
                if line.strip():
                    yield parse_json(line)
        return
    with Path(path).expanduser().open("rb") as fp:
        for num, raw in enumerate(fp, 1):
            if not raw.strip():
                continue
            try:
                yield json.loads(raw)
            except ValueError:
                if not raw.endswith(b"\n"):
                    warnings.add("末行尚未写完，稍后重新更新")
                    break
                raise ValueError("第 %d 行日志损坏，已停止，未写入。" % num)


def collect(args, path):
    kind = args.source
    if kind == "summary":
        return [], "summary", [], ""
    check(kind == "codex" or not args.thread, "--thread 仅用于 Codex。")
    warnings, ids, rows = set(), set(), []
    for event in records(kind, path, warnings):
        check(isinstance(event, dict), "输入应为逐条消息对象。")
        if kind == "codex" and event.get("type") == "session_meta":
            meta = event.get("payload") or {}
            sid = meta.get("id") or meta.get("session_id")
            if sid:
                ids.add(str(sid))
            if meta.get("forked_from_id"):
                warnings.add("此日志来自分支，可能包含继承的上文")
        if kind == "claude" and event.get("sessionId") and not event.get("isSidechain"):
            ids.add(str(event["sessionId"]))
        message = decode(kind, event, warnings)
        if message and message[1].strip():
            role, content, ident = message
            at = event.get("timestamp", event.get("at"))
            stamp = at if isinstance(at, str) and len(at) <= 80 else None
            rows.append((role, content, ident, stamp))
    check(len(ids) <= 1, "输入混合了多个会话，已停止。")
    if kind == "codex" and (not args.input or args.thread):
        expected = thread_id(args.thread or os.getenv("CODEX_THREAD_ID"))
        check(ids == {expected}, "日志内的 ID 与指定会话不一致，未写入。")
    if kind == "generic":
        check(bool(args.channel), "通用输入需使用 --channel 指定来源窗口的稳定名称。")
    label = next(iter(ids), None) or args.channel
    if not label:
        label = Path(path).name
        warnings.add("日志缺少会话 ID，已按文件名标识来源")
    stream = digest(kind + "\0" + label)
    result = []
    for i, (role, content, ident, at) in enumerate(rows, 1):
        if i < args.start:
            continue
        if kind == "generic":
            check(isinstance(ident, (str, int)) and str(ident).strip(),
                  "每条通用消息需要稳定 id，分批追加时递增，重试时沿用。")
        key = "id:" + str(ident) if ident else "row:" + str(i)
        result.append(dict(id=digest(stream + "\0" + key), source=kind, role=role,
                           stream=stream, at=at, content=content))
    check(result, "没有可保存的可见文字消息。检查来源或 --start，不能将摘要当作原文。")
    coverage = ("partial" if kind == "generic" or args.start > 1 or args.partial else "log")
    if args.start > 1:
        warnings.add("按指定起始消息截取")
    return result, coverage, sorted(warnings), stream
