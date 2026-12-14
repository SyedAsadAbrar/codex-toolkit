# Codex Toolkit

A small, dependency-free toolkit for more efficient local Codex workflows.
Designed for everyday **Codex chat in VS Code**; the CLI launcher is optional.

## What it does

- Shared engineering instructions: targeted context, meaningful tests, batched
  verification, and selective delegation across repositories.
- Global model defaults and specialized agents for lightweight exploration,
  complex debugging, and architecture/security investigations.
- A deterministic optional CLI router that selects a model and effort from the
  opening prompt, preserves the current working directory, and supports manual
  overrides.
- Optional local usage monitoring using native Codex lifecycle hooks.
- An installer with dry run, non-destructive merging, backups, and rollback.

It is an independent community project, not an official OpenAI product.
It **cannot automatically change the active model or effort in an existing
native VS Code chat**; Codex's selected model remains authoritative. Agents
can use different models on bounded delegated subtasks. Savings are not
guaranteed: extra agents and retries can increase usage.

## Quick start: VS Code

Requirements: macOS or Linux, Python 3.11+, Node.js 20+, and a current Codex
extension or CLI with access to the chosen models. No API key or package install
is needed by the toolkit.

```sh
git clone https://github.com/SyedAsadAbrar/codex-toolkit.git
cd codex-toolkit
python3 install.py --dry-run --set-defaults
python3 install.py --set-defaults
```

Existing model/effort settings are preserved unless you explicitly pass
`--set-defaults`. Existing project overrides or an explicit chat model choice
can take precedence. Use `--no-monitoring` to skip installing new usage hooks.

Finish any running task, then run **Developer: Reload Window** from the VS Code
Command Palette (Cmd+Shift+P on macOS, Ctrl+Shift+P on Linux). If the extension
does not pick up the changes, quit and reopen VS Code. Start a fresh local
Codex chat and check the model picker. Review and trust the optional hooks in
Codex's hook UI or local CLI `/hooks` before monitoring begins.

You can now use Codex normally in any project. You do not need to start it
from the terminal for day-to-day work.

| Default main model | Effort |
| --- | --- |
| GPT-6.2 Sol | Medium |

| Specialist | Model | Effort |
| --- | --- | --- |
| global_lightweight | GPT-6 Luna | High |
| global_deep_debug | GPT-6.2 Sol | High |
| global_expert | GPT-6.2 Astra | High |

Verify availability using the Codex picker or `codex debug models`; model
catalogs and supported reasoning levels vary by client/account and change over
time. Instructions prefer working solo and delegating only an independent
subtask when its value outweighs extra context.

## Optional terminal router

If necessary, add the installed commands to PATH:
```sh
export PATH="$HOME/.local/bin:$PATH"
```
To persist this, add the line once to your shell startup file (e.g. ~/.zshrc).
The installer deliberately does not modify shell startup files.

```sh
codex-auto --dry-run "Fix a typo in README.md"
codex-auto "Implement the settings page"
codex-auto --tier expert "Investigate a race condition"
codex-auto --exec "Fix a typo in main.py"
```

| Tier | Model | Effort |
| --- | --- | --- |
| Quick | GPT-6 Luna | Low |
| Standard | GPT-6.2 Sol | Medium |
| Deep | GPT-6.2 Sol | High |
| Expert | GPT-6.2 Astra | Medium |

Risk and scope take priority over cheap edits; uncertain prompts use Sol.
The rule-based classifier is a recommendation, not semantic understanding.
It classifies the opening prompt only and starts a separate authenticated CLI
session. Use the native model picker for existing chats.

## Local usage

```sh
codex-usage
```

After hooks are trusted, the report summarizes observed model request attempts,
available token counts and recommended-vs-active models. It does not collect
prompt text, source files, messages, credentials, error text or working
directories; data remains in the local Codex home. Counts can be incomplete,
include retries and do not represent billing totals; the 5 MiB log cap
requires archival or removal to resume logging.

## Safety, updates and rollback

The installer uses `CODEX_HOME` or `~/.codex`, and defaults to
`~/.local/bin` for command launchers. Override these with `--codex-home`
and `--bin-dir`. It does not modify authentication, sandbox/approval policies,
or existing unrelated configuration. Conflicting files and a global
AGENTS.override.md are reported rather than overwritten.

Every change is backed up; retain the printed backup location.

```sh
git pull
python3 install.py --dry-run
python3 install.py
python3 install.py --rollback /path/to/printed/backup --dry-run
python3 install.py --rollback /path/to/printed/backup
```

Rollback restores the selected installation's changes only if the installed
files have not since been edited. It does not delete usage logs. Existing
Codex trust records might need review after updates. To disable monitoring,
disable the hooks in Codex or restore the backup that added them.

## Benchmark

Measure the shared testing and context policy with matched baseline/toolkit
runs on disposable product fixtures. See [paired benchmark](benchmark/README.md)
for the plan, real-request opt-in and report interpretation.

```sh
python3 benchmark/run.py        # plan only
python3 benchmark/run.py --run  # six actual Codex requests
```

## Development

```sh
npm test
```

The tests verify routing, argument safety, working-directory preservation,
installation/rollback and privacy using a temporary Codex home and a fake
CLI; no live requests or real credentials are used.

## References

- [Codex config basics](https://learn.chatgpt.com/docs/config-file/config-basic)
- [Subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents)
- [Hooks](https://learn.chatgpt.com/docs/hooks)

MIT license.
