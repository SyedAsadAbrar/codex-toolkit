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

After hooks are trusted, the default report summarizes observed model request
attempts, available token counts and recommended-vs-active models.

For real work in the native VS Code chat, finish your current task, install
the update, reload the VS Code window, and start a fresh local Codex chat.
Review and trust the toolkit's **UserPromptSubmit**, **PostModelRequest** and
**PostToolUse** handlers in the hook UI. Existing unrelated hooks are preserved.
Then work normally; these reports do not make model requests.

```sh
codex-usage --sessions
codex-usage --session SESSION_ID
codex-usage --session SESSION_ID --json
codex-usage --compare BASELINE_SESSION_ID TOOLKIT_SESSION_ID
```

The session list includes recent and older attributed sessions, newest first,
and an unattributed group for legacy events without a session ID. Detailed
reports include observed turns, attempts, failures/cancellations, input/output,
known uncached input, recommendation mismatches, agent-tagged attempts,
distinct agent IDs, tool categories and repeated calls. JSON includes all
fields and coverage caveats. The comparison helper accepts two distinct
attributed sessions and reports their metrics side by side; it does not run
or configure Codex or establish that the implementations are equivalent.

The three hooks observe supported events only. Cache and reasoning counts
may be subsets of input/output; missing counts are not zero usage. Check
`withCounts` and `withCacheCounts` against `attempts`. Uncached input sums
only attempts where both input and cache counts were present and valid.
Counts include retries and do not represent billing or quota totals.

Tool monitoring counts observed invocations, read-like, test-like, check-like
and explicit edit calls. The leading shell command heuristic recognizes common
commands (including Swift and Xcode checks), not every script or compound
command; it cannot tell how many files were actually read or tests added.
Repeat detection counts additional invocations with the same shell command
or supported direct-read arguments and working directory within one session.
A repeated check after a code change can be necessary; repeats are review
signals, not automatically waste. A hook delivering the same tool-call ID
twice is deduplicated in a report. Zero tool observations may mean unavailable,
untrusted, or unsupported hooks rather than zero tool usage.

Privacy: the tracker does not persist prompt text, source files, messages,
working directories, commands, tool arguments, results, credentials, or
error text. For recognized shell and read calls it stores a session-scoped
keyed fingerprint, not the original input. The randomly generated local
`usage-fingerprint.key` is private (mode 0600); keep it on your machine and
do not share it or the raw usage log. Reports omit fingerprints and the key,
but still include session/turn identifiers and model/usage metadata.
No telemetry is sent by the toolkit. The existing 5 MiB log cap requires
archival of `usage.jsonl` to resume logging; tool events fill it faster.
The monitoring hook emits no model-visible feedback and does not block tools,
although local process execution adds some wall-clock overhead.

### Native VS Code A/B comparison

First collect a few normal development sessions. Choose a real scoped bug or
feature and use two disposable Git worktrees from the same commit. Run two
fresh local VS Code chats with the same prompt, explicit model/effort, project
instructions and permissions. To isolate the global guidance, preserve the
existing global AGENTS.md and temporarily remove **only** the toolkit-managed
block for the baseline. Finish other Codex tasks first, reload the window and
start a new chat after changing the file; restore the exact original afterwards.
Keep the same monitoring hooks in both arms and avoid delegation in the pilot.
Do not delete or roll back the entire user Codex configuration. The instructions
do not automatically change the active model in an IDE chat.

Record the two session IDs with `codex-usage --sessions`. Independently
verify the same product acceptance in both worktrees, inspect diffs and
record elapsed time separately; session timestamps can include idle time.
Only compare matched, independently accepted tasks. Then run
`codex-usage --compare BASELINE_SESSION_ID TOOLKIT_SESSION_ID`.
The helper reports observed metrics, not an end-to-end benchmark or a
claim of savings. Do not use the same session for both arms. For the first
observation phase, no duplicate implementation or extra model requests
are needed.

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
