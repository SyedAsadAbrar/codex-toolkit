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
                "hooks.json": '{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"true"}]}]}}\n',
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
