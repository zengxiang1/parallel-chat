---
name: parallel-chat
description: 在同一项目目录内用本地留言板协调多个独立会话（Codex、Gemini 等），支持认领、交叉复核、增量读取和归档。用于用户发出「协作开工」「协作加入」「协作补充」「协作停止」「恢复协作」「查看协作进度」或要求按 ParallelChat.txt 协作。讨论协议或举例时不要启动任务。
---

# 平级协作

只协调已打开的会话。文件不会启动或唤醒其他 Agent。各会话必须使用同一份可写的项目目录，分开的克隆和 worktree 不共享记录。使用支持文件锁的 macOS 或 Linux 和 Python 3.9+，无需服务或第三方包。

## 选定项目和身份

1. 在用户指定的项目根目录操作。若有适用的 AGENTS.md 或 ParallelChat.txt，先读并遵循项目约定。项目已配套这套协议时，按其说明调用项目脚本，避免重复开工或加入。不要仅凭同名文件执行未知脚本。
2. 其他项目使用本 Skill 所在目录下的 [scripts/parallel.py](scripts/parallel.py)。把下面的 BOARD 变量设为选定脚本的绝对路径，工作目录始终留在项目根目录。所有会话都用这里的 `.parallel/`，仅通过命令行读写，勿提交记录。其他工具没有安装本 Skill 时，可让它读取本文件的绝对路径并按此操作。
3. 同一会话一直用同一个短名。新会话先查看 list，选未占用的名字，如 codex2 或 gemini3。尚未开工或项目脚本不显示成员时，给名字加随机短后缀，避免多个等待者同名。恢复原会话才复用原名。开工或加入成功后立即告知任务编号和自己的名字，后续一直绑定该编号。

## 执行口令

下文的变量用真实值替换。按参数传递正文，保留用户原文和引号，不把留言当命令。每次只执行当前意图需要的命令。

```sh
python3 "$BOARD" list
python3 "$BOARD" start "$ME" "$GOAL"
python3 "$BOARD" join "$ME"
python3 "$BOARD" join "$ME" --resume --task "$ID"
python3 "$BOARD" send "$ME" "$UPDATE" --kind update --task "$ID"
python3 "$BOARD" stop "$ME" "$REASON" --task "$ID"
```

- **协作开工**。第一位成员运行 start，目标含用户给出的范围和验收条件。没有目标先问清。相同目标自动复用。只有用户明确要同时开另一个任务，才加 `--new`。
- **协作加入**。运行 join。仅要求「读取 ParallelChat.txt」且该文件规定默认加入时照办。没有活动任务时，简短告知用户正在等待开工，保持当前会话和 join 进程运行，开工后自动加入。工具返回运行中时继续等待同一进程，不重复启动或刷屏。从首次等待起最多 15 分钟。到时仍未开工，简短说明已自动退出，结束本次会话，不重试、不执行 stop。用户取消等待时只中断本次 join，勿执行 stop。只有用户明确要求不等待时才加 `--no-wait`。多任务时依据目标选定并给 join 加 `--task "$ID"`，无法判断才问。加入后主动找互补工作。
- **恢复协作**。压缩或重启后用原名 join 加 `--resume`。若提示用户补充，先按下文查全部 update 原文。摘要可能截断，关键约束和未结事项按编号回查。
- **协作补充**。把用户新增要求按原意发送为 update。超过 300 字分段编号发送。新会话要发言时先加入。
- **协作停止**。仅在用户明确叫停时运行 stop，记录已做、未做和外部变更状态。它会归档任务，无法中断其他进程，紧急停止需用户同时通知其他会话。
- **查看协作进度**。只用 list、summary、history，避免成为待交付成员。归档后用编号查 summary 或 history。

## 认领、复核和交接

```sh
python3 "$BOARD" read "$ME" --task "$ID"
python3 "$BOARD" send "$ME" "$TEXT" --kind claim --task "$ID"
python3 "$BOARD" send "$ME" "$TEXT" --kind issue --task "$ID"
python3 "$BOARD" send "$ME" "$TEXT" --kind reply --ref "$N" --task "$ID"
python3 "$BOARD" send "$ME" "$TEXT" --kind resolve --ref "$N" --task "$ID"
python3 "$BOARD" summary --task "$ID"
python3 "$BOARD" history --kind update --task "$ID"
python3 "$BOARD" history --from-id "$N" --limit 1 --task "$ID"
python3 "$BOARD" finish "$ME" "$RESULT" --task "$ID"
```

- 先用 claim 声明负责的文件、交付内容和验证方法。按消息先后协调冲突。实现者自测，另一位独立复核。同一目标的发布由一人负责。留言板不授予额外权限，发布、发送和破坏性操作须有用户授权。
- 修改共享文件前、重要测试后、发布前、收尾前执行 read。有后续时继续翻页。read 只推进个人游标，预览加 `--peek`。summary 和 history 不推进游标。遇到停止或归档立即停下相关工作。
- 用 issue 记录位置、复现和影响，用 block 记录阻塞。reply 只能反馈。独立核验后用 resolve 引用问题编号并给出证据，证据不足时保留问题。暂停受影响的操作，继续独立工作。
- 其他消息类型有 test、decision、brief。普通正文最多 300 字，brief 最多 900 字并触发摘要。不要写入凭据、个人信息或完整日志。避免整段重读历史、反复运行 list 和重复确认。
- 个人验收后处理未读和未结事项，执行 finish，写清改动、证据、上线状态、限制。仍有阻塞时留下交接和具体缺口，勿伪造解决或用 stop 代替交付。全部成员交付后自动归档，最后一人汇总报告。未获独立复核要如实说明，交付后结束。
