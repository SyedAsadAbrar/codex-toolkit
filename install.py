#!/usr/bin/env python3
"""Install user-local Codex optimizations. Python 3.11+; no additional packages."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile
import tomllib

SOURCE = Path(__file__).resolve().parent
START = "<!-- codex-global:begin -->"
END = "<!-- codex-global:end -->"
DEFAULTS = {"model": "gpt-6.2-sol", "model_reasoning_effort": "medium"}

def read(path):
    return path.read_text(encoding="utf-8") if path.exists() else ""

def config_text(old, force):
    parsed = tomllib.loads(old)
    result = old
    for key, value in DEFAULTS.items():
        if key not in parsed:
            result = f'{key} = "{value}"\n' + result
        elif force and parsed[key] != value:
            # Only replace a simple root assignment; validate the entire semantic diff.
            pattern = rf'(?m)^(\s*{key}\s*=\s*)(?:"[^"\n]*"|\x27[^\x27\n]*\x27)([ \t]*(?:#.*)?$)'
            result, n = re.subn(pattern, lambda m: m[1] + json.dumps(value) + m[2], result, count=1)
            if n != 1:
                raise ValueError(f"Cannot safely replace {key}; edit it manually.")
    expected = dict(parsed)
    for key, value in DEFAULTS.items():
        if force or key not in expected:
            expected[key] = value
    if tomllib.loads(result) != expected:
        raise ValueError("Unexpected TOML change; no files written.")
    return result

def instructions(old):
    if old.count(START) != old.count(END) or old.count(START) > 1:
        raise ValueError("Malformed managed AGENTS block.")
    block = START + "\n" + read(SOURCE / "config" / "AGENTS.md").strip() + "\n" + END
    if START in old:
        if old.index(START) > old.index(END):
            raise ValueError("Malformed AGENTS block.")
        return re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: block, old, count=1, flags=re.S)
    return old.rstrip() + ("\n\n" if old.strip() else "") + block + "\n"

def hooks_text(old, node, usage, previous):
    data = json.loads(old) if old.strip() else {}
    hooks = data.setdefault("hooks", {})
    command = f"{shlex.quote(node)} {shlex.quote(str(usage))}"
    for event in ("UserPromptSubmit", "PostModelRequest", "PostToolUse"):
        entries = hooks.setdefault(event, [])
        # Remove only the exact prior managed handler, not unrelated handlers.
        for entry in list(entries):
            handlers = entry.get("hooks", [])
            entry["hooks"] = [h for h in handlers if not (
                h.get("type") == "command" and h.get("command") in (command, previous)
                and h.get("statusMessage") == "Codex usage monitor")]
            if handlers and not entry["hooks"]:
                entries.remove(entry)
        entries.append({"hooks": [{"type": "command", "command": command, "timeout": 5,
                                    "statusMessage": "Codex usage monitor"}]})
    return json.dumps(data, indent=2) + "\n", command

def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()

def write(path, content, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(content)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--rollback", type=Path, help="restore a specific installation backup; refuses later edits")
    parser.add_argument("--set-defaults", action="store_true", help="explicitly replace existing root model/effort defaults")
    parser.add_argument("--no-monitoring", action="store_true", help="do not install new usage hooks (does not remove existing ones)")
    parser.add_argument("--codex-home", type=Path, default=Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")))
    parser.add_argument("--bin-dir", type=Path, default=Path.home() / ".local/bin")
    args = parser.parse_args()
    home, bin_dir = args.codex_home.expanduser().resolve(), args.bin_dir.expanduser().resolve()
    target = home / "global-optimization"
    if args.rollback:
        backup = args.rollback.expanduser().resolve()
        if backup.parent != target / "backups":
            raise ValueError("Backup must be inside the selected Codex home backups directory.")
        manifest = json.loads(read(backup / "manifest.json"))
        for entry in manifest:
            path = Path(entry["path"])
            if path.is_symlink() or not path.exists() or digest(read(path)) != entry["installed_sha256"]:
                raise ValueError(f"File changed after install; refusing rollback: {path}")
        for entry in reversed(manifest):
            path = Path(entry["path"])
            print(("Would restore " if args.dry_run else "Restore ") + str(path))
            if args.dry_run:
                continue
            if entry["existed"]:
                write(path, read(backup / entry["backup"]), entry["mode"])
            else:
                path.unlink()
        return
    node = shutil.which("node")
    if not node:
        raise ValueError("Node.js must be available on PATH.")
    if (home / "AGENTS.override.md").exists():
        raise ValueError("AGENTS.override.md takes precedence. Reconcile it manually before installing.")
    state_path = target / "managed.json"
    state = json.loads(read(state_path)) if state_path.exists() else {}
    managed = state.get("files", {})
    planned = {}
    def add(path, content, mode=0o600, owned=False):
        if path.is_symlink():
            raise ValueError(f"Refusing to replace symlink: {path}")
        if owned and path.exists() and digest(read(path)) not in (managed.get(str(path)), digest(content)):
            raise ValueError(f"File exists and is not an unchanged managed file: {path}")
        planned[path] = (content, mode if not path.exists() else path.stat().st_mode & 0o777)
    config = home / "config.toml"
    add(config, config_text(read(config), args.set_defaults))
    add(home / "AGENTS.md", instructions(read(home / "AGENTS.md")))
    for agent in sorted((SOURCE / "agents").glob("*.toml")):
        tomllib.loads(read(agent))
        add(home / "agents" / agent.name, read(agent), owned=True)
    router = target / "codex-router.mjs"
    usage = target / "usage.mjs"
    add(router, read(SOURCE / "codex-router.mjs"), owned=True)
    add(usage, read(SOURCE / "usage.mjs"), owned=True)
    for name, script, extra in (("codex-auto", router, ""), ("codex-usage", usage, " --report")):
        add(bin_dir / name, "#!/bin/sh\nexec " + shlex.quote(node) + " " + shlex.quote(str(script)) + extra + ' "$@"\n', 0o755, owned=True)
    command = state.get("hook_command")
    if not args.no_monitoring:
        hooks = home / "hooks.json"
        content, command = hooks_text(read(hooks), node, usage, command)
        add(hooks, content)
        if "hooks" in tomllib.loads(read(config)):
            print("Note: Existing inline hooks are preserved; Codex may warn about both hook formats.")
    updated = dict(managed)
    updated.update({str(p): digest(c) for p, (c, _) in planned.items()})
    add(state_path, json.dumps({"files": updated, "hook_command": command}, indent=2) + "\n")
    changed = {p: (c, m) for p, (c, m) in planned.items() if not p.exists() or read(p) != c}
    effective = tomllib.loads(planned[config][0])
    print(f"User defaults: {effective.get('model')} / {effective.get('model_reasoning_effort')}; project and chat overrides may win.")
    for p in changed:
        print(("Would update " if args.dry_run else "Update ") + str(p))
    if args.dry_run or not changed:
        print("Dry run; no files written." if args.dry_run else "Already up to date.")
        return
    backup = target / "backups" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup.mkdir(parents=True, mode=0o700)
    manifest = []
    for i, (p, (content, _)) in enumerate(changed.items()):
        item = {"path": str(p), "installed_sha256": digest(content), "existed": p.exists()}
        if p.exists():
            item["backup"] = str(i)
            item["mode"] = p.stat().st_mode & 0o777
            (backup / str(i)).write_text(read(p), encoding="utf-8")
            (backup / str(i)).chmod(0o600)
        manifest.append(item)
    (backup / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    installed = []
    try:
        for p, (content, mode) in changed.items():
            write(p, content, mode)
            installed.append(p)
    except Exception:
        for item in reversed(manifest):
            p = Path(item["path"])
            if p not in installed:
                continue
            if item["existed"]:
                write(p, read(backup / item["backup"]), item["mode"])
            else:
                p.unlink()
        raise
    print(f"Backup: {backup}")
    print(f"Add to shell PATH if needed: export PATH={shlex.quote(str(bin_dir))}:$PATH")
    print("Restart Codex / start a fresh chat. Review and trust the monitor with /hooks if enabled.")
    print("Existing authorization, authentication, shell startup files and permission policy were not changed.")

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError) as error:
        sys.exit(f"Installation stopped: {error}")
