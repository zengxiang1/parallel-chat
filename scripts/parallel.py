#!/usr/bin/env python3
"""Local, task-scoped message board for agents sharing a POSIX workspace."""
import argparse
import fcntl
import json
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

# All peers run from the same workspace root, even with separate skill installations.
ROOT = Path.cwd() / ".parallel"
TZ = timezone(timedelta(hours=8))
KINDS = {
    "note": "留言", "claim": "认领", "issue": "问题", "block": "阻塞",
    "reply": "反馈", "resolve": "已核实处理", "decision": "决策",
    "update": "用户补充", "test": "验证", "brief": "交接摘要",
    "finish": "交付", "stop": "停止",
}
BATCH, CHARS = 20, 4000
JOIN_TIMEOUT = 15 * 60


def write(path, data):
    """Replace a small file atomically, including cursors and current.txt."""
    if not isinstance(data, str):
        data = json.dumps(data, ensure_ascii=False)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
        f.write(data.rstrip() + "\n")
    os.replace(f.name, path)


@contextmanager
def locked():
    if ROOT.is_symlink():
        raise ValueError("拒绝使用链接到其他目录的 .parallel")
    ROOT.mkdir(mode=0o700, exist_ok=True)
    with (ROOT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not os.path.lexists(ROOT / ".gitignore"):
            write(ROOT / ".gitignore", "*")
        yield


def clean(text, limit):
    text = text.strip()
    if not text or len(text) > limit:
        raise ValueError(f"内容需为 1 到 {limit} 字符")
    return text


def clip(text, limit):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def label(m):
    ref = f" → #{m['ref']}" if m.get("ref") else ""
    return f"#{m['id']} {m['agent']}【{KINDS[m['kind']]}】{ref} {m['text']}"


def events(path, offset=0):
    """Seek directly to the requested byte boundary. Never count UTF-8 characters as bytes."""
    with path.open("rb") as f:
        f.seek(offset)
        for line in f:
            if not line.endswith(b"\n"):
                raise ValueError("留言板末行不完整，请先核对末行，已停止写入")
            offset += len(line)
            yield json.loads(line), offset


def agent_name(raw):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}", raw):
        raise ValueError("Agent 名限英文字母、数字、下划线和短横线，首字符用字母或数字")
    return raw.lower()


def active():
    return sorted(p for p in ROOT.iterdir() if re.fullmatch(r"\d{8}-\d{3,}", p.name)
                  and (p / "goal.md").exists() and not (p / "result.md").exists())


def update_current():
    tasks = active()
    write(ROOT / "current.txt", tasks[-1].name if tasks else "")


def select_task(args):
    if getattr(args, "task", None):
        if not re.fullmatch(r"\d{8}-\d{3,}", args.task) or not (ROOT / args.task / "goal.md").is_file():
            raise ValueError("任务编号不存在")
        return ROOT / args.task
    tasks = active()
    if args.cmd == "start":
        goal = clean(args.goal, 4000)
        for t in tasks:
            if (t / "goal.md").read_text().strip() == goal:
                return t
        if tasks and not args.new:
            raise ValueError("已有其他目标。用 list 查看，确需并行开新任务时加 --new")
        day = datetime.now(TZ).strftime("%Y%m%d")
        n = 1 + max((int(p.name.split("-")[1]) for p in ROOT.glob(day + "-*")
                     if re.fullmatch(r"\d{8}-\d{3,}", p.name)), default=0)
        t = ROOT / f"{day}-{n:03d}"
        t.mkdir(mode=0o700)
        (t / "cursors").mkdir()
        (t / "chat.jsonl").touch(mode=0o600)
        write(t / "summary.md", "尚无阶段摘要。")
        write(t / "goal.md", goal)
        update_current()
        return t
    if not tasks:
        return None
    if len(tasks) > 1:
        raise ValueError("多个任务进行中，请用 list 核对后加 --task 编号")
    return tasks[0]


class Board:
    """The append-only log is authoritative. Replay at most one unsummarized batch."""
    def __init__(self, folder):
        self.folder = folder
        self.log = folder / "chat.jsonl"
        self.snapshot = folder / "checkpoint.json"
        self.goal = (folder / "goal.md").read_text().strip()
        self.result = folder / "result.md"
        self.people = sorted(p.stem for p in (folder / "cursors").glob("*.json"))
        self.state = json.loads(self.snapshot.read_text()) if self.snapshot.exists() else {
            "id": 0, "offset": 0, "open": {}, "done": {}, "highlights": {}, "stop": None,
        }
        self.base = {"id": self.state["id"], "offset": self.state["offset"]}
        self.size = 0
        if self.log.stat().st_size < self.base["offset"]:
            raise ValueError("留言板短于摘要记录，已停止操作")
        for msg, end in events(self.log, self.base["offset"]):
            self.apply(msg, end)

    def apply(self, msg, end):
        s = self.state
        who, kind, number = msg["agent"], msg["kind"], msg["id"]
        if number != s["id"] + 1:
            raise ValueError("消息编号不连续，已停止操作")
        s["id"], s["offset"] = number, end
        self.size += len(msg["text"])
        if kind in ("issue", "block"):
            s["open"][str(number)] = msg
        elif kind == "resolve":
            s["open"].pop(str(msg["ref"]))
        elif kind == "stop":
            s["stop"] = msg
        if kind == "update":
            s["updates"] = s.get("updates", 0) + 1
        if kind == "finish":
            s["done"][who] = msg
        else:
            s["done"].pop(who, None)
        if kind in ("claim", "decision", "update", "brief", "test", "resolve", "note", "reply"):
            key = f"{kind}/{who}" if kind in ("claim", "test", "note", "reply") else kind
            s["highlights"][key] = msg

    def summary(self):
        s = self.state
        lines = [f"任务 {self.folder.name} · 截至 #{s['id']}", "目标 " + clip(self.goal, 115)]
        if s.get("updates"):
            lines.append(f"用户补充共 {s['updates']} 条，原文用 history --kind update 查询")
        pending = list(s["open"].values())
        if pending:
            lines.append(f"未结 {len(pending)} 项，按编号用 history 回查")
            lines.extend(clip(label(m), 90) for m in pending[:3])
            if len(pending) > 3:
                lines.append(clip("其余 " + " ".join("#" + str(m["id"]) for m in pending[3:]), 90))
        highlights = s["highlights"]
        for key in ("update", "brief", "decision"):
            if key in highlights:
                lines.append(clip(label(highlights[key]), 330 if key == "brief" else 125))
        recent = [m for k, m in highlights.items() if "/" in k and m["agent"] not in s["done"]]
        for m in sorted(recent + list(s["done"].values()), key=lambda m: -m["id"]):
            lines.append(clip(label(m), 110))
        text = "\n".join(lines)
        return text if len(text) <= 999 else text[:977] + "…\n更多内容按编号回查。"

    def append(self, who, kind, text, ref=None):
        s = self.state
        if kind == "resolve" and str(ref) not in s["open"]:
            raise ValueError("请用 --ref 指定一个尚未解决的问题编号")
        if ref is not None and not 1 <= ref <= s["id"]:
            raise ValueError("引用编号不存在")
        msg = dict(id=s["id"] + 1, time=datetime.now(TZ).isoformat(timespec="seconds"),
                   agent=who, kind=kind, text=clean(text, 900 if kind == "brief" else 300), ref=ref)
        with self.log.open("ab") as f:
            f.write((json.dumps(msg, ensure_ascii=False) + "\n").encode())
            f.flush()
            os.fsync(f.fileno())
            end = f.tell()
        self.apply(msg, end)
        if s["id"] - self.base["id"] >= BATCH or self.size >= CHARS or kind in ("brief", "finish", "stop"):
            write(self.folder / "summary.md", self.summary())
            write(self.snapshot, s)
        print(f"{self.folder.name} #{msg['id']} {KINDS[kind]}已记录")

    def cursor(self, who):
        return self.folder / "cursors" / (who + ".json")

    def read(self, who, join=False, peek=False, resume=False, limit=BATCH):
        cursor = self.cursor(who)
        if join:
            print(f"任务 {self.folder.name} · 目标\n{self.goal}")
            if self.base["id"]:
                print((self.folder / "summary.md").read_text().strip())
            if self.state["open"]:
                print(clip("当前未结 " + " ".join("#" + k for k in self.state["open"]), 180))
            if self.state.get("updates"):
                print(f"用户补充共 {self.state['updates']} 条，执行前用 history --kind update 核对原文")
        pos = json.loads(cursor.read_text()) if cursor.exists() else self.base.copy()
        if resume:
            # Restore context after compaction, without skipping pre-checkpoint unread messages.
            pos = min((pos, self.base.copy()), key=lambda item: item["id"])
        if pos["offset"] > self.state["offset"]:
            raise ValueError("已读位置超出留言板，已停止读取")
        shown = 0
        size = 0
        for msg, end in events(self.log, pos["offset"]):
            if msg["agent"] != who or resume:
                if shown >= limit or (shown and size + len(msg["text"]) > CHARS):
                    break
                print(label(msg))
                shown += 1
                size += len(msg["text"])
            pos = {"id": msg["id"], "offset": end}
        if not shown:
            print("暂无新留言")
        if pos["id"] < self.state["id"]:
            print(f"已显示至 #{pos['id']}，仍有后续消息，请继续 read")
        sys.stdout.flush()
        if not peek:
            write(cursor, pos)

    def finish(self, who, text, stop=False):
        if not stop:
            if self.state["open"]:
                raise ValueError("仍有未结问题，请先核验并用 resolve 回复，或记录阻塞")
            pos = json.loads(self.cursor(who).read_text())
            if any(m["agent"] != who for m, _ in events(self.log, pos["offset"])):
                raise ValueError("有未读留言，先 read 再交付")
        self.append(who, "stop" if stop else "finish", text)
        waiting = set(self.people) - self.state["done"].keys()
        if waiting and not stop:
            print("尚未交付", ", ".join(sorted(waiting)))
            return
        outcome = "已停止" if stop else "已结束"
        entries = [label(m) for m in self.state["done"].values()]
        if stop:
            entries.append(label(self.state["stop"]))
        write(self.result, f"# {self.folder.name} {outcome}\n\n{self.goal}\n\n" + "\n".join(entries) +
              "\n\n" + self.summary())
        update_current()
        print(f"{outcome}，记录保存在 {self.result}")


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    for name in ("start", "join", "read", "send", "summary", "history", "finish", "stop", "list"):
        p = commands.add_parser(name)
        if name not in ("start", "list"):
            p.add_argument("--task", help="任务编号")
        if name not in ("summary", "history", "list"):
            p.add_argument("agent", type=agent_name)
        if name == "start":
            p.add_argument("goal")
            p.add_argument("--new", action="store_true", help="允许与另一目标并行")
        if name == "join":
            p.add_argument("--resume", action="store_true", help="恢复已有任务，不等待新任务")
            p.add_argument("--no-wait", action="store_true", help="没有活动任务时立即返回，默认最多等待 15 分钟")
        if name == "read":
            p.add_argument("--peek", action="store_true")
        if name in ("read", "history"):
            p.add_argument("--limit", type=int, choices=range(1, BATCH + 1), default=BATCH)
        if name == "history":
            p.add_argument("--from-id", type=int, default=1)
            p.add_argument("--kind", choices=KINDS)
        if name == "send":
            p.add_argument("text")
            p.add_argument("--kind", choices=list(KINDS)[:-2], default="note")
            p.add_argument("--ref", type=int)
        if name == "finish":
            p.add_argument("text", nargs="?", default="个人工作已完成，详见本轮记录")
        if name == "stop":
            p.add_argument("text", help="用户停止指令及当前状态")
    return parser.parse_args()


def enter_task(args):
    deadline = None
    while True:
        # Select and register atomically, but never hold the lock while waiting.
        if args.cmd == "start" or os.path.lexists(ROOT):
            with locked():
                folder = select_task(args)
                if folder:
                    board = Board(folder)
                    if board.result.exists():
                        raise ValueError("该任务已归档，仅可使用 summary 或 history")
                    print(f"项目 {ROOT.parent} · 成员 {args.agent}")
                    board.read(args.agent, join=True, resume=getattr(args, "resume", False))
                    return
        if args.task:
            raise ValueError("任务编号不存在")
        if args.no_wait or args.resume:
            print("当前没有进行中的协作任务")
            return
        if deadline is None:
            deadline = time.monotonic() + JOIN_TIMEOUT
            print(f"{args.agent} 正在等待协作开工（{ROOT.parent}），最多等待 15 分钟，按 Ctrl+C 取消。", flush=True)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            print("等待 15 分钟仍未开工，已自动退出。")
            return
        time.sleep(min(1, remaining))


def main():
    args = arguments()
    if args.cmd in ("start", "join"):
        return enter_task(args)
    if not ROOT.exists():
        if args.cmd in ("list", "summary") and not getattr(args, "task", None):
            print("当前没有进行中的协作任务")
            return
        raise ValueError("当前目录没有协作记录，请核对项目目录和任务编号")
    with locked():
        if args.cmd == "list":
            tasks = active()
            for t in tasks:
                print(t.name, clip((t / "goal.md").read_text(), 90))
                names = sorted(p.stem for p in (t / "cursors").glob("*.json"))
                print("  已加入", ", ".join(names) or "无")
            if not tasks:
                print("当前没有进行中的协作任务")
            return
        folder = select_task(args)
        if not folder:
            if args.cmd == "summary":
                print("当前没有进行中的协作任务")
                return
            raise ValueError("当前没有进行中的协作任务")
        board = Board(folder)
        if args.cmd == "summary":
            print(board.result.read_text().strip() if board.result.exists() else board.summary())
            return
        if args.cmd == "history":
            if not 1 <= args.from_id <= max(1, board.state["id"]):
                raise ValueError("指定的消息编号不存在")
            count = 0
            for msg, _ in events(board.log):
                if msg["id"] < args.from_id or (args.kind and msg["kind"] != args.kind):
                    continue
                if count == args.limit:
                    if args.kind:
                        print(f"仍有后续，请从 --from-id {msg['id']} 继续")
                    break
                print(label(msg))
                count += 1
            if not count:
                print("无匹配留言")
            return
        if board.result.exists():
            raise ValueError("该任务已归档，仅可使用 summary 或 history")
        if args.agent not in board.people:
            raise ValueError("请先 join 当前任务")
        if args.cmd == "read":
            board.read(args.agent, peek=args.peek, limit=args.limit)
        elif args.cmd == "send":
            board.append(args.agent, args.kind, args.text, args.ref)
        else:
            board.finish(args.agent, args.text, stop=args.cmd == "stop")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (ValueError, OSError) as exc:
        sys.exit(f"操作未完成，{exc}")
