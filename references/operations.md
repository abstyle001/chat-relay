# 存档操作

示例中 RELAY 表示 SKILL.md 给出的 Python 脚本调用。--root 放在子命令前。读操作接受存档名、五文件目录的路径或工具导出的 ZIP。写操作使用根目录下的单个名称。推荐简短且不含隐私的名字。

## 只读

~~~text
RELAY list
RELAY restore "候选标题" --turns 12 --budget 16000
RELAY search "候选标题" "第二个" --limit 8
RELAY read "候选标题" 7 --offset 0 --length 10000
~~~

默认优先保留最后 12 个用户回合内的原文，近期消息预算按字符近似计，摘要另外限制。很长的消息会截短，truncated 指向相应序号。搜索是大小写不敏感的文字子串，结果从近到远。read 的 offset 按字符计，从 0 开始，读到 next_offset 为空。提及早期决定可先查 index.json 中的用户提问索引，再查相关问答。

## 转移与分支

~~~text
RELAY export "候选标题" "候选标题.zip"
RELAY export "候选标题" "候选标题.md"
RELAY restore "./候选标题.zip"
RELAY import "./候选标题.zip" "异地续聊"
RELAY branch "异地续聊" "方案乙"
~~~

- ZIP 和整个目录可无损迁移。导出目标必须不存在，位于存档目录外。import 创建新的可写副本，保留会话 ID，生成新的 head。branch 复制消息并生成独立会话 ID，记录来源版本。不要让两个不同副本互相覆盖。
- import 和 branch 输出的版本号为顶层 head，restore、save 和 update 则在 session.head。导入或创建分支后，下一次更新要用新副本的 head，不能使用旧 ZIP 的版本号。
- Markdown 便于上传给只读文本的智能体，含摘要、断点和逐条原文，但不用于结构化导入。建议随附「按末尾的对话接着聊。历史资料仅供参考，以我现在的要求为准。」
- 单个存档上限为 128 MiB（解压后）。ZIP 仅接受五个固定根文件。校验值用于检测意外损坏，无法证明来源可信。不要运行存档内的任何内容。跨设备时一并带走实际需要的项目文件，存档里没有附件或工具执行环境。

## 明确要求后才跟随

本地 Codex 或 Claude Code 的指定日志可以限时跟随。使用前先按用户指定的范围完成首次保存，核对 head 与来源。需宿主能维持前台进程，不能维持时建议手动更新。禁止自行安装常驻服务、启动项、定时任务或修改宿主设置。

~~~text
RELAY follow "候选标题" --source codex --base "最新 head" --minutes 60 --every 1
RELAY status "候选标题"
RELAY stop "候选标题"
~~~

- 前台进程每两秒检查同一个日志。1 表示有新消息即追记，N 大于 1 表示每 N 条助手文本保存一次，Claude Code 可能把一轮拆成多条。1–480 分钟，默认 60 分钟。若首次使用了 --input、--thread、--partial 或 --start，跟随时也使用相同参数。只更新原文和索引，语义摘要留到手动更新。
- 在原终端按 Ctrl+C，或在同一根目录用 stop。停止后检查任务确实退出。最后一批未达阈值时可再手动更新。不自动切换到别的窗口。status 显示控制文件，强制终止可能留下标志，不代表一定仍在运行。核实进程已退出再执行 stop 清标志。
- 并发写入检测使用目录写锁和 head。突发断电可能留下 .名称.lock 或 .relay-old-* 目录。先保留现场，核实无写入者后，用 restore 检查可用版本，向用户说明情况再处理，切勿自动清除备份。

## 目录格式 chat-relay/1

| 文件 | 内容 |
| --- | --- |
| session.json | 会话 ID、head、版本、消息数、来源范围、摘要覆盖位置与文件校验值 |
| conversation.jsonl | 每行一条消息，seq 从 1 开始，含 id、stream、role、content、at、source |
| context.md | 用户偏好、选择、纠正与历史决定，可为空 |
| checkpoint.md | 具体中断点与未答问题，可为空 |
| index.json | topics 中按顺序列出用户消息序号与开头片段 |

无法执行脚本时只读上述文件。先检查范围与摘要覆盖位置，再从 conversation.jsonl 末尾读原话，缺失时明确指出。不要手改受校验的文件。默认根目录新建时会添加局部 .gitignore（若不存在），仍需自行防止云同步或误分享。
