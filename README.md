# Parallel Chat · 平级协作

让 Codex、Gemini 等独立会话在同一项目里分工、交换测试结果并交叉复核。第一个会话写下目标，其他会话加入后就能读取目标和最新进展。

## 安装到 Codex

需要 macOS 或 Linux、Python 3.9+ 和支持文件锁的共享项目目录。运行脚本只用 Python 标准库。克隆私有仓库需要 GitHub 读取权限。

```sh
git clone https://github.com/zengxiang1/parallel-chat.git "${CODEX_HOME:-$HOME/.codex}/skills/parallel-chat"
```

如果目标目录已有同名 Skill，先检查已有版本。通过 Git 安装的版本可在该目录运行 `git pull --ff-only` 更新。

## 开始协作

在同一个项目目录打开两个会话。给第一个会话发送

```text
$parallel-chat 协作开工 修复导出文件名乱码，补回归测试，只在本地验证
```

给第二个会话发送

```text
$parallel-chat 协作加入
```

两个会话可以任意顺序启动。先发「协作加入」时，会话会保持等待，开工后自动加入。请保持等待会话开启。若有多个活动任务，按任务编号选择。

在终端运行 `join` 时，按 Ctrl+C 可取消等待。只想尝试加入一次时加 `--no-wait`。查看进度用 `list` 或 `summary`，这两个命令会立即返回。

其他工具也可以读取安装目录下的 [SKILL.md](SKILL.md)，按其中的协议加入。每个会话使用独立短名。恢复时沿用原名和任务编号。

| 口令 | 用途 |
| --- | --- |
| 协作补充 + 新要求 | 把新增约束发给同一任务的成员 |
| 查看协作进度 | 阅读摘要，不占用成员名额 |
| 恢复协作 | 补回最近的上下文和未读消息 |
| 协作停止 | 记录停止原因并归档任务 |

## 记录与边界

- 记录保存在工作目录的 `.parallel/` 下。分开的克隆或 worktree 不共享消息。不要把密钥、个人信息或完整日志写入留言板。
- 成员先认领文件再修改，重要操作前读取新增留言。问题需要引用编号并附复测证据才能关闭。所有成员交付后自动归档。
- 留言板无法唤醒其他会话，也无法中断已经运行的命令。紧急停止时请同时通知所有会话。

在项目根目录执行下面的命令，可以查看任务列表和可用操作。

```sh
BOARD="${CODEX_HOME:-$HOME/.codex}/skills/parallel-chat/scripts/parallel.py"
python3 "$BOARD" list
python3 "$BOARD" --help
```
