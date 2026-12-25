# 选定来源

脚本只接受一个指定来源。示例沿用 SKILL.md 的 RELAY 简写。命令行不要放对话内容、密钥或嵌套 shell 表达式。

## Codex

- 保存本窗口用 --source codex。脚本仅在 CODEX_HOME（默认 ~/.codex）的 sessions 日期目录及 archived_sessions 中匹配 CODEX_THREAD_ID 对应的精确文件名并核对 session_meta。也可用 --thread 指定用户选中的 UUID 或 --input 指定单一日志路径。
- 解析 response_item 中角色为 user 的 input_text 和 assistant 的 final_answer/output_text。跳过开发者消息、思考、进度和工具。旧版无 phase 时注明区别。选择题保留可见问题和答案，跳过已知环境包装。
- 无法可靠定位时使用宿主提供的当前会话可见历史接口或用户指定的导出文件。若只能取得部分内容，明确说明；不要尝试枚举其他聊天。
- 使用时仍在生成的答复可能尚未落盘。保存只涵盖已可读的文字，本次保存的确认回复往往要到下次更新才收录。

## Claude Code

使用 --source claude --input "用户选定的单个会话.jsonl"。可用宿主提供的精确当前日志路径。读取 user/assistant 的 message.content 文本，过滤 isMeta、isSidechain、压缩摘要、工具结果及非 text 内容。若多次重试、分叉或格式与预期不同，先核对实际选中的对话路径，必要时改用用户指定的分支导出和通用输入。不要猜测最新文件。

## 跨窗口与通用来源

- 同一窗口重复更新可重读整个指定日志。来源 ID 与消息 ID 决定重复项，两次确实说过的同一句话要保留。新宿主换来源但沿用存档。跨宿主复制了旧对话时，明确截去重叠的前缀，不按文字全局去重。
- --start N 表示从原始来源过滤后第 N 条可见消息开始，序号从 1 起。原生日志会为每个来源记住已选起点，更新时不会往前补录。通用输入可分批，每批请自行排除无关片段。窗口已聊过其他私事时，不把那些内容混入本存档。无法安全划定边界时，请用户指定范围或提供目标片段。
- 通用格式是 UTF-8 JSON 数组或 JSONL，每条含稳定 id、role、content，可选 timestamp。只允许 user 和 assistant 的原文。一个来源窗口固定一个 --channel，另一个窗口改用新值。每轮的新消息用新 id，重复导入必须复用原 id。只掌握文字片段时仍可用，始终标记 partial。不可通过臆测补全压缩掉的历史。

~~~json
[{"id":"u1","role":"user","content":"先看第二个标题。"},{"id":"a1","role":"assistant","content":"第二个是《潮汐表》。"}]
~~~

~~~text
RELAY save "候选标题" --source generic --channel editor-01 --input "messages.json" --notes "notes.json"
RELAY update "候选标题" --base "最新 head" --source generic --channel editor-02 --input "more.jsonl"
~~~

无法取得任何原文时，先说明缺口。只有用户接受仅摘要才用 --source summary --notes "notes.json"。主文件不会伪造任何问答。

## 摘要输入

--notes 接受 JSON 对象，两个键都可省略其一，每个字段至多 24000 字。更新时提供的字段将整体替换旧值，未提供的保留，旧断点通过 stale_notes 提示。与未知历史相关的字段宁缺勿编。重要结论尽量附消息序号，避免指向不确定的序号。

~~~json
{"context":"标题按原顺序为《归航》《潮汐表》。用户已排除第一项，要求口语化。","checkpoint":"正讨论第二个标题。用户要求再短一点，尚未给出修改稿。"}
~~~

--notes - 或通用 --input - 可由宿主通过 UTF-8 标准输入传递一份数据，不能同时占用标准输入。若需临时文件，用当前任务的私有临时目录，避免把原文写到仓库、Skill 安装目录或永久日志。完成后仅清理本次创建的临时输入。使用 Python subprocess 时传参数列表、shell=False 和 UTF-8 字节，避免引号和中文编码问题。
