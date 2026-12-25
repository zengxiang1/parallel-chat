"""Exercise join with independent processes in an isolated project."""
import contextlib
import io
import runpy
import select
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


CLI = Path(__file__).resolve().parents[1] / "scripts" / "parallel.py"


class JoinTests(unittest.TestCase):
    def setUp(self):
        project = tempfile.TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.root = Path(project.name)
        self.command = [sys.executable, str(CLI)]

    def call(self, *args, fail=False):
        result = subprocess.run(self.command + list(args), cwd=self.root, timeout=5,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode != 0, fail, result.stderr + result.stdout)
        return result.stderr if fail else result.stdout

    def waiting(self, name):
        proc = subprocess.Popen(self.command + ["join", name], cwd=self.root,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def cleanup():
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
            proc.stderr.close()

        self.addCleanup(cleanup)
        self.assertTrue(select.select([proc.stdout], [], [], 5)[0], "missing wait notice")
        self.assertIn("等待协作开工", proc.stdout.readline())
        self.assertIsNone(proc.poll())
        return proc

    def test_two_waiters_before_first_start(self):
        peers = [self.waiting(name) for name in ("one", "two")]
        self.assertFalse((self.root / ".parallel").exists())
        self.call("start", "lead", "初次协作")
        for peer in peers:
            out, err = peer.communicate(timeout=5)
            self.assertEqual(peer.returncode, 0, err)
            self.assertIn("初次协作", out)
            self.assertNotIn("等待协作开工", out)
        for name in ("one", "two"):
            self.call("send", name, "已加入")

    def test_wait_after_archive_releases_lock(self):
        self.call("start", "lead", "旧目标")
        self.call("finish", "lead")
        peer = self.waiting("peer")
        self.call("start", "lead", "新目标")
        out, err = peer.communicate(timeout=5)
        self.assertEqual(peer.returncode, 0, err)
        self.assertIn("新目标", out)
        self.assertNotIn("旧目标", out)

    def test_timeout_after_fifteen_minutes(self):
        # Advance a virtual monotonic clock instead of sleeping for 15 minutes.
        now = 42.0

        def advance(seconds):
            nonlocal now
            self.assertGreater(seconds, 0)
            now += seconds
            self.assertLessEqual(now, 42 + 900)

        enter = runpy.run_path(str(CLI))["enter_task"]
        args = SimpleNamespace(cmd="join", task=None, agent="peer", no_wait=False, resume=False)
        out = io.StringIO()
        with patch.dict(enter.__globals__, ROOT=self.root / ".parallel"), \
                patch("time.monotonic", side_effect=lambda: now), \
                patch("time.sleep", side_effect=advance), contextlib.redirect_stdout(out):
            enter(args)
        self.assertEqual(now, 42 + 900)
        self.assertEqual(out.getvalue().count("等待协作开工"), 1)
        self.assertIn("自动退出", out.getvalue())
        self.assertFalse((self.root / ".parallel").exists())

    def test_cancel_only_waiter(self):
        peer = self.waiting("peer")
        peer.send_signal(signal.SIGINT)
        out, err = peer.communicate(timeout=5)
        self.assertEqual(peer.returncode, 130, out + err)
        self.assertNotIn("Traceback", err)
        self.call("start", "lead", "继续开工")
        self.assertIn("已结束", self.call("finish", "lead"))

    def test_nonblocking_queries_and_explicit_tasks(self):
        for args in (("list",), ("summary",), ("join", "peer", "--no-wait"),
                     ("join", "peer", "--resume")):
            self.assertIn("没有进行中", self.call(*args))
        self.assertIn("不存在", self.call("join", "peer", "--task", "20000101-001", fail=True))
        self.call("start", "lead", "任务 A")
        self.call("start", "lead", "任务 B", "--new")
        self.assertIn("多个任务", self.call("join", "peer", fail=True))
        task = self.call("list").split()[0]
        self.assertIn("任务 A", self.call("join", "peer", "--task", task))
