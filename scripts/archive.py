"""Portable versioned transcript bundles. Only five named UTF-8 files may be imported."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
import uuid
import zipfile

from adapters import check, digest, parse_json


FILES = ("session.json", "conversation.jsonl", "context.md", "checkpoint.md", "index.json")
LIMIT = 128 * 1024 * 1024
KINDS = {"codex", "claude", "generic", "summary"}
HEX = re.compile("[0-9a-f]{64}")
UID = re.compile("[0-9a-f]{32}")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def data(obj):
    return (compact(obj) + "\n").encode("utf-8")


def valid_name(value):
    check(isinstance(value, str) and re.fullmatch(r"[\w\u3400-\u9fff][\w\u3400-\u9fff .()-]{0,79}", value)
          and value.rstrip(" .") == value and not value.lower().endswith(".zip")
          and not re.match(r"(?i)^(CON|PRN|AUX|NUL|COM\d|LPT\d)(\.|$)", value),
          "存档名需为 1–80 字的单一文件夹名，可使用中英文、数字、空格、下划线和短横线。")
    return value


def ordinary(p):
    return not p.is_symlink() and not getattr(p, "is_junction", lambda: False)()


def target(root, name):
    p = root / valid_name(name)
    check(ordinary(root) and ordinary(p), "存档路径不能是链接。")
    return p


def resolve(root, text):
    direct = Path(text).expanduser()
    if direct.is_absolute() or len(direct.parts) > 1 or text.startswith(".") or direct.suffix.lower() == ".zip":
        return direct
    return target(root, text)


def fresh(name):
    return {
        "format": "chat-relay/1", "id": uuid.uuid4().hex, "name": valid_name(name),
        "created": now(), "rev": 0, "sources": [], "warnings": [], "context_at": 0,
        "checkpoint_at": 0
    }, [], {"context": "", "checkpoint": ""}


def index_rows(rows):
    result = []
    for r in rows:
        if r["role"] == "user":
            result.append([r["seq"], " ".join(r["content"][:150].split())[:72]])
    return {"topics": result}


def pack(bundle):
    meta, rows, notes = bundle
    meta.update(count=len(rows), updated=now(), rev=meta["rev"] + 1, head=uuid.uuid4().hex)
    files = {
        "conversation.jsonl": b"".join(data(row) for row in rows),
        "index.json": data(index_rows(rows)),
        "context.md": notes["context"].encode("utf-8"),
        "checkpoint.md": notes["checkpoint"].encode("utf-8")
    }
    meta["checksums"] = {k: digest(raw) for k, raw in files.items()}
    files["session.json"] = data(meta)
    check(sum(map(len, files.values())) <= LIMIT, "存档超过 128 MiB，请拆分会话。")
    return files


def read_files(p):
    check(ordinary(p), "不能从链接读取存档。")
    if p.is_dir():
        paths = [p / n for n in FILES]
        check(all(f.is_file() and ordinary(f) for f in paths), "存档缺少必要文件或含链接。")
        check(sum(f.stat().st_size for f in paths) <= LIMIT, "存档超过 128 MiB。")
        return {f.name: f.read_bytes() for f in paths}
    check(p.is_file() and p.suffix.lower() == ".zip", "找不到存档。请指定 .sessions 下的名称、存档目录或 ZIP。")
    check(p.stat().st_size <= LIMIT + 65536, "压缩包过大。")
    with zipfile.ZipFile(p) as z:
        check(sorted(z.namelist()) == sorted(FILES), "ZIP 只能含五个规定的根文件，不接受子目录或额外文件。")
        check(sum(f.file_size for f in z.infolist()) <= LIMIT, "压缩包解压后超过 128 MiB。")
        check(all(f.compress_type in (0, 8) and not (f.flag_bits & 1) for f in z.infolist()),
              "请使用普通未加密的存档 ZIP。")
        return {n: z.read(n) for n in FILES}


def validate_meta(m):
    check(isinstance(m, dict) and m.get("format") == "chat-relay/1", "不支持此存档版本。")
    valid_name(m.get("name"))
    check(all(UID.fullmatch(str(m.get(k, ""))) for k in ("id", "head")), "无效的存档标识。")
    check(all(type(m.get(k)) is int and m[k] >= 0 for k in ("rev","count","context_at","checkpoint_at"))
          and max(m["context_at"], m["checkpoint_at"]) <= m["count"], "存档序号错误。")
    check(isinstance(m.get("sources"), list) and all(isinstance(s, dict) and s.get("source") in KINDS
          and s.get("coverage") in ("partial", "log", "summary")
          and isinstance(s.get("stream"), str) and (not s["stream"] or HEX.fullmatch(s["stream"]))
          and type(s.get("start",1)) is int and s.get("start",1)>=1
          for s in m["sources"]), "无效的来源信息。")
    check(isinstance(m.get("warnings"), list) and all(isinstance(w,str) for w in m["warnings"])
          and isinstance(m.get("updated"), str) and isinstance(m.get("checksums"), dict), "元信息格式错误。")
    return m


def unpack(files):
    meta = validate_meta(parse_json(files["session.json"]))
    check(all(meta["checksums"].get(k) == digest(files[k]) for k in FILES[1:]),
          "校验失败，文件可能被修改或同步未完成。保留原件，请重新复制。")
    rows, seen = [], set()
    for line in files["conversation.jsonl"].splitlines():
        r = parse_json(line)
        check(isinstance(r, dict) and set(r) == {"seq", "role", "content", "source", "stream", "id", "at"}
              and r.get("role") in ("user","assistant") and r["source"] in KINDS - {"summary"}
              and isinstance(r["content"], str) and r["content"].strip()
              and r["seq"] == len(rows) + 1 and (r["at"] is None or isinstance(r["at"], str))
              and HEX.fullmatch(str(r["stream"])) and HEX.fullmatch(str(r["id"])) and r["id"] not in seen,
              "消息无效、序号不连续或 ID 重复。")
        seen.add(r["id"])
        rows.append(r)
    check(len(rows) == meta["count"] and parse_json(files["index.json"]) == index_rows(rows),
          "存档消息数或索引异常。")
    notes = {k: files[k+".md"].decode("utf-8") for k in ("context","checkpoint")}
    check(all(len(x) <= 24000 for x in notes.values()), "摘要或断点过长。")
    return meta, rows, notes


def load(p):
    return unpack(read_files(p))


def info(m):
    return {k: m[k] for k in ("name","id","rev","head","updated","count","context_at","checkpoint_at")} | {
        "coverage": sorted({s["source"] + "/" + s["coverage"] for s in m["sources"]}),
        "warnings": m["warnings"]}


def scoped(meta, batch, source, start):
    """Never backfill a deliberately excluded prefix when a native log is re-read."""
    incoming, scope, warnings, stream = batch
    if source not in ("codex","claude"):
        return batch, 1
    floor = max([start] + [s.get("start", 1) for s in meta["sources"] if s["stream"] == stream])
    if floor > start:
        incoming = incoming[floor-start:]
        check(incoming, "日志短于先前选定的起点，无法安全更新。请核实来源。")
        scope = "partial"
    return (incoming, scope, warnings, stream), floor


def append(bundle, batch, source, notes, start=1):
    meta, rows, current = bundle
    batch, floor = scoped(meta, batch, source, start)
    incoming, scope, warnings, stream = batch
    by_id = {r["id"]:r for r in rows}
    initial = len(rows)
    for r in incoming:
        old = by_id.get(r["id"])
        if old is not None:
            check((r["role"], r["content"]) == (old["role"], old["content"]),
                  "同一来源消息 ID 的内容发生变化，未覆盖。请单独保存变更后的会话。")
            continue
        row = {**r, "seq":len(rows)+1}
        rows.append(row)
        by_id[r["id"]] = row
    if scope == "summary":
        check(notes and any(isinstance(v,str) and v.strip() for v in notes.values()), "仅摘要模式需提供真实摘要。")
    check(isinstance(notes,dict) and set(notes) <= {"context","checkpoint"}, "摘要包仅接受 context 和 checkpoint。")
    before = (dict(current), meta["context_at"], meta["checkpoint_at"])
    for k,v in notes.items():
        check(isinstance(v,str) and 0 < len(v.strip()) and len(v) <= 24000, "每个摘要或断点应为 1 至 24000 字。")
        current[k] = v
        meta[k+"_at"] = len(rows)
    record = dict(source=source, stream=stream, coverage=scope, start=floor)
    changed = record not in meta["sources"] or not set(warnings).issubset(meta["warnings"])
    if record not in meta["sources"]:
        meta["sources"].append(record)
    meta["warnings"] = sorted(set(meta["warnings"] + warnings))
    return len(rows)-initial, changed or len(rows)!=initial or before != (current,meta["context_at"],meta["checkpoint_at"])


@contextmanager
def exclusive(p):
    root = p.parent
    check(ordinary(root), "存档根目录不能是链接。")
    root.mkdir(parents=True, exist_ok=True)
    if root.name == ".sessions" and not (root / ".gitignore").exists():
        try:
            with (root / ".gitignore").open("x", encoding="utf-8") as f:
                f.write("*\n")
        except FileExistsError:
            pass
    lock = root / ("." + p.name + ".lock")
    try:
        fp = lock.open("x")
    except FileExistsError:
        raise ValueError("另一个写入正在进行，或上次异常留下锁。先核对存档和备份。")
    try:
        fp.close()
        yield
    finally:
        lock.unlink(missing_ok=True)


def remove_owned(folder):
    for filename in FILES:
        (folder / filename).unlink(missing_ok=True)
    folder.rmdir()


def commit(p, bundle, previous=None):
    """Caller holds exclusive(). Stage and verify all bytes before swapping directories."""
    files = pack(bundle)
    unpack(files)
    temp = Path(tempfile.mkdtemp(prefix=".relay-new-",dir=p.parent))
    backup = p.with_name(".relay-old-" + uuid.uuid4().hex)
    try:
        for name, raw in files.items():
            with (temp / name).open("xb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
        load(temp)
        if previous:
            check(ordinary(p) and p.is_dir() and {c.name for c in p.iterdir()} == set(FILES),
                  "仅能更新标准五文件目录，额外文件请放在存档之外。")
            check(load(p)[0]["head"] == previous, "版本已变化，先恢复最新存档。")
            p.rename(backup)
        else:
            check(not p.exists() and ordinary(p), "同名存档已存在，请改名或明确更新。")
        try:
            temp.rename(p)
        except BaseException:
            if previous and not p.exists():
                backup.rename(p)
            raise
        if previous:
            remove_owned(backup)
    finally:
        if temp.exists():
            remove_owned(temp)


def copy_bundle(src, dest, branch):
    bundle = load(src)
    meta = bundle[0]
    if branch:
        meta.update(parent={"id":meta["id"], "head":meta["head"]},id=uuid.uuid4().hex, rev=0, created=now())
    meta["name"] = valid_name(dest.name)
    with exclusive(dest):
        commit(dest,bundle)
    return info(meta)
