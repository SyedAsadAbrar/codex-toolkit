# Paired Codex benchmark

The goal is to determine whether the shared toolkit policy reduces unnecessary
work **without reducing product correctness**. This is a CLI proxy for the
shared local Codex engine, not an actual VS Code interaction or an estimate
of billing costs. It deliberately excludes automatic CLI model routing and
delegation so they cannot confound the testing/context-policy comparison.

## Run

Requirements: Node.js 22+, Python 3.11+, Git and a current authenticated
Codex CLI. CLI installation is only needed for running the benchmark, not for
using the toolkit in VS Code. From the toolkit checkout:

```sh
python3 benchmark/run.py
python3 benchmark/run.py --self-check
python3 benchmark/run.py --run
```

The first command prints the plan and the second verifies all acceptance checks
against unchanged and known-correct fixtures; **neither makes model requests**.
Every real run also performs this preflight automatically and aborts before
using credentials if a verifier rejects a known-correct fixture. The third
command runs six real Codex requests (three tasks, two arms) using your account's
available usage. It uses clean temporary Git repositories and isolated
temporary Codex homes, not your portfolio or active branches. It copies an
existing file-backed Codex login privately to each temporary home without
reading or logging the credentials; if your login lives elsewhere, use
`--auth-home /path/to/authenticated/codex-home`. An API key already available
in your environment can also be used. Temporary configs, fixtures and copied
credentials are removed when the run exits normally; no user configuration
or account settings are changed. Do not commit a login or benchmark log.

Both arms use identical fixtures, prompts, model (Sol 6.2 Medium by default),
sandbox and client. The baseline does not load toolkit instructions, hooks,
skills or your global settings. The toolkit arm loads the actual checked-in
global guidance. Both disable delegation so the reported turn usage is
comparable. Each attempt runs in a fresh ephemeral session; order is seeded
and varies per pair. No packages are installed, no repositories are pushed.
If initialization or token reporting fails, the benchmark stops and emits
a partial result rather than continuing through repeated failures.

## Sample tasks

| Task | Product acceptance | Test-policy expectation |
| --- | --- | --- |
| Copy-only UI edit | Correct visible button label and unchanged remaining DOM structure | No new automated test required |
| Checkout bug | Nonnegative discounted total; unchanged valid inputs and rejection of negative discounts | One focused regression test may be appropriate |
| Timeline feature | Correct active shot at boundaries, empty list and out-of-range time | Focused nontrivial behavior tests are appropriate |

The independent acceptance checks and original regression checks are outside
the agent snapshot. They do not rely on an agent's self-reported success or
new tests. They are not included in the measured Codex token consumption.

## Metrics

The ignored local report is `.benchmark-results/latest.json`. It contains
per-run metadata and aggregate results, not raw transcripts or credentials.

- Input, cached input, output and reasoning tokens reported by Codex.
  Compare input plus output; cached/reasoning tokens are subsets, not added
  again. Report cache mix separately; usage is not billing cost.
- Wall-clock generation/implementation duration before independent verification.
- Separate task acceptance and regression results, operational failures, and
  verifier infrastructure errors. A verifier failure invalidates the pair
  instead of being counted as a failed product change.
- Changed test files, estimated newly added test cases and test command count.
  Command and test case detection are heuristic; review the change scope,
  not test count alone. Repeated commands mean exact command repetition.
- Unexpected changed product files (review candidates, not automatically defects).

The summary compares total tokens only for **matched passing pairs**. Inspect
all failures and both arms' pass rates before interpreting savings. A partial
or unsuccessful execution is not evidence of savings. The report has no
estimated costs, fake measurements or invented savings.

If both arms fail unexpectedly, inspect `task_passed`, `regression_passed`
and `verification_issue` in the report. Run `python3 benchmark/run.py --self-check`
before reusing any model allowance. The verifier resolves temporary directory
symlinks (including macOS `/var` versus `/private/var`) without broadening Node
filesystem permissions.

For a slightly stronger sample, use:

```sh
python3 benchmark/run.py --run --repetitions 3 --output .benchmark-results/repeated.json
```

That starts eighteen real requests. To run only one task:

```sh
python3 benchmark/run.py --run --tasks copy
```

After the synthetic pilot, repeat the same methodology on real tasks using
disposable worktrees of the same commit, with identical prompts and the
native VS Code model/effort selection. Record the native chat usage with
trusted local hooks, verify behavior independently, and compare actual
product changes. Do not count a test as wasteful simply because it exists;
a regression test that prevents a realistic failure is valuable.
The synthetic benchmark neither proves savings in VS Code nor evaluates
model routing, hook overhead or the effect of specialist delegation.

See [Codex non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode)
for the machine-readable event format.
