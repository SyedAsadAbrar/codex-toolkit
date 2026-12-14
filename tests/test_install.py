"""Integration tests for installation and monitoring without a real Codex account."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class InstallerTest(unittest.TestCase):
    def test_install_route_monitor_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "codex home"
            bin_dir = root / "bin"
            work = root / "another repo"
            for folder in (home, bin_dir, work):
                folder.mkdir()
            original = {
                "config.toml": 'model = "existing-model"\n[projects."/tmp"]\ntrust_level = "trusted"\n',
                "AGENTS.md": "Original guidance\n",
                "hooks.json": '{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"true"}]}],"PostToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"true"}]}]}}\n',
                "auth.json": '{"test":"not a real credential"}\n',
            }
            for filename, contents in original.items():
                (home / filename).write_text(contents)
            cmd = [sys.executable, str(ROOT / "install.py"), "--codex-home", str(home),
                   "--bin-dir", str(bin_dir)]

            def run(*args):
                return subprocess.run([*cmd, *args], capture_output=True, text=True, check=True).stdout

            run("--dry-run", "--set-defaults")
            self.assertFalse((bin_dir / "codex-auto").exists())
            self.assertEqual((home / "config.toml").read_text(), original["config.toml"])
            run("--set-defaults")
            self.assertIn("Already up to date", run("--set-defaults"))
            self.assertIn("Original guidance", (home / "AGENTS.md").read_text())
            self.assertIn('trust_level = "trusted"', (home / "config.toml").read_text())
            self.assertIn('"Stop"', (home / "hooks.json").read_text())
            tool_hooks = json.loads((home / "hooks.json").read_text())["hooks"]["PostToolUse"]
            self.assertEqual(tool_hooks[0], {"matcher": "Bash", "hooks": [{"type": "command", "command": "true"}]})
            self.assertEqual(len(tool_hooks), 2)
            self.assertEqual(tool_hooks[1]["hooks"][0]["statusMessage"], "Codex usage monitor")
            self.assertEqual((home / "auth.json").read_text(), original["auth.json"])

            fake = bin_dir / "codex"
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$PWD" "$@"\n')
            fake.chmod(0o755)
            call = subprocess.run([str(bin_dir / "codex-auto"), "--exec", "Fix a typo in main.py"],
                                  cwd=work, env={**os.environ, "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"]},
                                  capture_output=True, text=True, check=True)
            self.assertEqual(Path(call.stdout.splitlines()[0]).resolve(), work.resolve())
            self.assertIn("gpt-6-luna", call.stdout)

            monitor = home / "global-optimization/usage.mjs"
            for event in [
                {"hook_event_name": "UserPromptSubmit", "prompt": "Fix a typo in README.md private-fixture",
                 "cwd": "/private-fixture", "model": "gpt-6.2-sol", "turn_id": "1"},
                {"hook_event_name": "PostModelRequest", "model": "gpt-6.2-sol", "turn_id": "1",
                 "status": "completed", "error": "private-fixture",
                 "token_usage": {"input_tokens": 100, "output_tokens": 20}},
            ]:
                subprocess.run([shutil.which("node"), str(monitor)], input=json.dumps(event),
                               text=True, check=True)
            log = (monitor.parent / "usage.jsonl").read_text()
            self.assertNotIn("private-fixture", log)
            self.assertEqual(json.loads(log.splitlines()[1])["tokens"]["input_tokens"], 100)
            report = subprocess.run([str(bin_dir / "codex-usage")], capture_output=True, text=True, check=True)
            self.assertIn("gpt-6.2-sol", report.stdout)
            backup = next((monitor.parent / "backups").iterdir())
            run("--rollback", str(backup), "--dry-run")
            self.assertTrue((bin_dir / "codex-auto").exists())
            run("--rollback", str(backup))
            for filename, contents in original.items():
                self.assertEqual((home / filename).read_text(), contents)
            self.assertFalse((bin_dir / "codex-auto").exists())

    def test_usage_session_comparison_and_private_repeat_tracking(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home, bin_dir = root / "home", root / "bin"
            subprocess.run([sys.executable, str(ROOT / "install.py"), "--codex-home", str(home),
                            "--bin-dir", str(bin_dir)], capture_output=True, text=True, check=True)
            monitor = home / "global-optimization/usage.mjs"
            private = "/private-fixture-secret"
            def record(event, session="baseline", turn="t1", **fields):
                data = {"hook_event_name": event, "session_id": session, "turn_id": turn,
                        "cwd": private, "model": "gpt-6.2-sol", **fields}
                result = subprocess.run([shutil.which("node"), str(monitor)], input=json.dumps(data),
                                        capture_output=True, text=True, check=True)
                self.assertEqual(result.stdout, "")
            def shell(command, tool_id, session="baseline", cwd=private, turn="t1", **fields):
                record("PostToolUse", session, turn, tool_name="Bash", tool_use_id=tool_id,
                       tool_input={"command": command, "workdir": cwd, "description": "private-description"},
                       tool_response="private-tool-result", **fields)
            def report(*args):
                return json.loads(subprocess.run([str(bin_dir / "codex-usage"), *args, "--json"],
                                                 capture_output=True, text=True, check=True).stdout)

            record("UserPromptSubmit", prompt="Fix a typo in README.md private-prompt")
            record("PostModelRequest", status="completed", token_usage={"input_tokens": 100,
                    "cached_input_tokens": 80, "output_tokens": 10, "reasoning_output_tokens": 2})
            record("PostModelRequest", turn="t2", status="failed", agent_id="agent-1")
            record("PostModelRequest", turn="t2", status="completed", token_usage={"input_tokens": 50,
                    "output_tokens": 5})
            shell("cat " + private, "read-1")
            shell("cat " + private, "read-1")  # duplicate event, not a repeat
            shell("cat " + private, "read-2")
            shell("cat " + private, "read-3", cwd="/another-private-dir")  # different working directory
            shell("xcodebuild test -scheme PrivateScheme", "test-1")
            shell("xcodebuild test -scheme PrivateScheme", "test-2", turn="t2")
            record("PostToolUse", tool_name="apply_patch", tool_use_id="edit-1",
                   tool_input={"command": "private-patch"})
            record("PostToolUse", tool_name="mcp__filesystem__read_file", tool_use_id="direct-1",
                   tool_input={"path": private, "offset": 0})
            record("PostToolUse", tool_name="mcp__filesystem__read_file", tool_use_id="direct-2",
                   tool_input={"offset": 0, "path": private})
            record("PostToolUse", tool_name="mcp__sensitive_service__search", tool_use_id="other-1",
                   tool_input={"query": "private-query"})
            shell("cat " + private, "toolkit-read-1", session="toolkit")
            record("PostModelRequest", session="toolkit", token_usage={"input_tokens": 50,
                    "cached_input_tokens": 0, "output_tokens": 5})
            record("PostModelRequest", session=None, token_usage={"input_tokens": 7, "output_tokens": 1})
            log = (monitor.parent / "usage.jsonl")
            with log.open("a") as f:
                f.write("malformed log line\n")
            text_log = log.read_text()
            for secret in (private, "private-prompt", "private-description", "private-tool-result",
                           "private-patch", "private-query", "PrivateScheme", "another-private-dir", "sensitive_service"):
                self.assertNotIn(secret, text_log)
            key = monitor.parent / "usage-fingerprint.key"
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)

            sessions = {s["sessionId"]: s for s in report("--sessions")["sessions"]}
            a, b = sessions["baseline"], sessions["toolkit"]
            self.assertEqual((a["attempts"], a["withCounts"], a["withCacheCounts"], a["uncachedInput"]),
                             (3, 2, 1, 20))
            self.assertEqual((a["input"], a["output"], a["failed"], a["agentsObserved"]), (150, 15, 1, 1))
            self.assertEqual((a["toolsObserved"], a["readLike"], a["testLike"], a["edits"]), (9, 5, 2, 1))
            self.assertEqual((a["repeatShell"], a["repeatRead"], a["repeatVerification"]), (2, 2, 1))
            self.assertEqual((b["repeatShell"], b["withCacheCounts"], b["uncachedInput"]), (0, 1, 50))
            self.assertEqual(sessions[None]["attempts"], 1)
            detail = report("--session", "baseline")
            self.assertEqual(detail["session"], a)
            self.assertEqual(len(detail["turns"]), 2)
            paired = report("--compare", "baseline", "toolkit")["comparison"]
            self.assertEqual([(r["arm"], r["attempts"]) for r in paired], [("baseline", 3), ("toolkit", 1)])
            invalid = subprocess.run([str(bin_dir / "codex-usage"), "--compare", "baseline", "missing"],
                                     capture_output=True, text=True)
            self.assertNotEqual(invalid.returncode, 0)

    def test_existing_unmanaged_launcher_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home, bin_dir = root / "home", root / "bin"
            bin_dir.mkdir()
            launcher = bin_dir / "codex-auto"
            launcher.write_text("existing user file")
            result = subprocess.run([sys.executable, str(ROOT / "install.py"), "--codex-home", str(home),
                                     "--bin-dir", str(bin_dir)], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(launcher.read_text(), "existing user file")
            self.assertFalse(home.exists())


if __name__ == "__main__":
    unittest.main()
