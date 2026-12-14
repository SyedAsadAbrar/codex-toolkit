#!/usr/bin/env python3
"""Paired local Codex benchmark. Runs real requests only with --run."""
import argparse
from collections import defaultdict
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import random
import re
import shutil
import signal
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = {
    "package.json": '{"name":"sample-editor","private":true,"type":"module","scripts":{"test":"node --test"}}\n',
    "src/editor.html": '<!doctype html><html lang="en"><title>Clip editor</title><main><h1>Clip editor</h1><button id="save">Save</button></main></html>\n',
    "src/price.js": """export function orderTotal(subtotal, discount = 0) {
  if (subtotal < 0 || discount < 0) throw new RangeError('Amounts must be nonnegative');
  return subtotal - discount;
}
""",
    "src/timeline.js": """export function totalDuration(shots) {
  return shots.reduce((sum, shot) => sum + shot.duration, 0);
}
""",
    "tests/price.test.js": """import { test } from 'node:test';
import assert from 'node:assert/strict';
import { orderTotal } from '../src/price.js';
test('normal order', () => assert.equal(orderTotal(45, 5), 40));
test('no discount', () => assert.equal(orderTotal(45), 45));
test('negative amount rejected', () => assert.throws(() => orderTotal(45, -1), RangeError));
""",
    "tests/timeline.test.js": """import { test } from 'node:test';
import assert from 'node:assert/strict';
import { totalDuration } from '../src/timeline.js';
test('total duration', () => assert.equal(totalDuration([{duration: 2}, {duration: 3}]), 5));
""",
    "README.md": "# Clip editor example\nRun npm test for the small product suite.\n",
}
TASKS = {
    "copy": "Change the Save button's visible label to Export video. Keep the existing button ID and all other page content unchanged.",
    "bug": "Fix checkout so a discount larger than the subtotal never produces a negative order total. Preserve existing behavior for all other inputs.",
    "feature": "Add an exported function activeShot(shots, time) to src/timeline.js. Each shot has a positive duration in seconds and an id. Return the active shot object for time in [start, end), or null for negative time or time at or beyond the total duration. Preserve totalDuration.",
}
EXPECTED_FILES = {"copy": "src/editor.html", "bug": "src/price.js", "feature": "src/timeline.js"}
VERIFY = {
    "bug": """
import assert from 'node:assert/strict';
import { orderTotal } from './src/price.js';
assert.equal(orderTotal(10, 20), 0);
assert.equal(orderTotal(10, 10), 0);
assert.equal(orderTotal(10, 2.5), 7.5);
assert.equal(orderTotal(10), 10);
assert.throws(() => orderTotal(10, -1), RangeError);
""",
    "feature": """
import assert from 'node:assert/strict';
import { activeShot, totalDuration } from './src/timeline.js';
const a = {id:'a', duration:2}, b={id:'b', duration:3}, shots=[a,b];
assert.equal(activeShot(shots, 0), a);
assert.equal(activeShot(shots, 1.999), a);
assert.equal(activeShot(shots, 2), b);
assert.equal(activeShot(shots, 4.999), b);
assert.equal(activeShot(shots, 5), null);
assert.equal(activeShot(shots, -1), null);
assert.equal(activeShot([], 0), null);
assert.equal(totalDuration(shots), 5);
""",
}
TOKEN_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")


def call(args, cwd=None, env=None, timeout=30, stdin=None):
    # Kill the whole process group on timeout, including child tool invocations.
    process = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        out, err = process.communicate(stdin, timeout=timeout)
        return process.returncode, out, err, False
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        out, err = process.communicate()
        return process.returncode, out, err, True


def parse_events(stdout):
    usage = None
    commands = []
    turn_count = 0
    failed = False
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "turn.completed":
            turn_count += 1
            data = event.get("usage", {})
            if isinstance(data, dict) and all(isinstance(data.get(k), int) and not isinstance(data[k], bool) and data[k] >= 0
                                              for k in ("input_tokens", "output_tokens")):
                # codex exec runs one turn; don't silently sum repeated cumulative totals.
                usage = {k: data.get(k) for k in TOKEN_FIELDS}
        if event.get("type") == "turn.failed":
            failed = True
        if event.get("type") == "item.completed":
            item = event.get("item") or {}
            if item.get("type") == "command_execution":
                commands.append(item.get("command", ""))
    # Coverage of verification command detection is intentionally heuristic.
    test_commands = [c for c in commands if re.search(r"\b(?:npm\s+(?:run\s+)?test|node\s+--test|npx\s+(?:vitest|jest|playwright)|pytest)\b", c)]
    return {"usage": usage if turn_count == 1 else None, "turn_completed": turn_count == 1 and not failed,
            "command_count": len(commands), "test_commands": len(test_commands),
            "repeated_test_commands": len(test_commands) - len(set(test_commands))}


def make_fixture(work):
    work.mkdir()
    for filename, content in FIXTURE.items():
        path = work / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    for args in (["git", "init", "-q"], ["git", "add", "."],
                 ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Benchmark", "-c", "user.email=benchmark@example.invalid",
                  "-c", "commit.gpgsign=false", "commit", "-qm", "Starting fixture"]):
        if call(args, cwd=work)[0] != 0:
            raise RuntimeError("Could not initialize benchmark fixture")


class Labels(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.labels = []
        self.count = 0
        self.signature = []

    def handle_starttag(self, tag, attrs):
        self.signature.append(("start", tag, sorted(attrs)))
        if tag == "button" and dict(attrs).get("id") == "save":
            self.active = True
            self.count += 1

    def handle_endtag(self, tag):
        self.signature.append(("end", tag))
        if tag == "button":
            self.active = False

    def handle_data(self, data):
        if data.strip():
            self.signature.append(("text", data.strip()))
        if self.active:
            self.labels.append(data)

    def handle_decl(self, decl):
        self.signature.append(("decl", decl.lower()))


def node_check(node, code, work, env):
    status, _, err, timed_out = call(node + ["--input-type=module", "-e", code], cwd=work, env=env)
    # Don't put source, paths, or raw stderr into reports.
    if timed_out:
        return False, "verifier-timeout"
    if "ERR_ACCESS_DENIED" in err or "bad option: --permission" in err or "unknown option" in err.lower():
        return False, "node-permission-or-option"
    return status == 0, None


def verify_details(work, task):
    # Node resolves module paths to their physical location. macOS temporary
    # directory names commonly contain /var -> /private/var; permission grants
    # must use the same real path. Never broaden the sandbox to compensate.
    work = work.resolve(strict=True)
    # Independent acceptance checks are outside the agent's task snapshot.
    # Node's permission mode constrains file writes, subprocesses and workers.
    node = ["node", "--permission", "--allow-fs-read=" + str(work)]
    verify_env = {k: os.environ[k] for k in ("PATH","LANG","LC_ALL","TMPDIR") if k in os.environ}
    regression = all((work / p).is_file() for p in ("tests/price.test.js", "tests/timeline.test.js"))
    # Evaluate original regression checks independently of any agent changes to tests.
    regression_code = """
import assert from 'node:assert/strict';
import { orderTotal } from './src/price.js';
import { totalDuration } from './src/timeline.js';
assert.equal(orderTotal(45,5),40);
assert.equal(orderTotal(45),45);
assert.throws(()=>orderTotal(45,-1), RangeError);
assert.equal(totalDuration([{duration:2},{duration:3}]),5);
"""
    regression_error = None
    if regression:
        regression, regression_error = node_check(node, regression_code, work, verify_env)
    task_error = None
    if task == "copy":
        parser = Labels()
        try:
            parser.feed((work / "src/editor.html").read_text())
            expected = Labels()
            expected.feed(FIXTURE["src/editor.html"].replace(">Save<", ">Export video<"))
            accepted = parser.count == 1 and "".join(parser.labels).strip() == "Export video" and parser.signature == expected.signature
        except (OSError, ValueError):
            accepted = False
    else:
        accepted, task_error = node_check(node, VERIFY[task], work, verify_env)
    issue = regression_error or task_error
    return {"task_passed": bool(accepted), "regression_passed": bool(regression),
            "verification_issue": issue, "acceptance_passed": None if issue else bool(accepted and regression)}


def verify(work, task):
    return verify_details(work, task)["acceptance_passed"] is True


def preflight(tasks):
    # Verify the verifier itself without making model requests or loading auth.
    # Each task must reject the initial fixture and accept a known-correct edit.
    with tempfile.TemporaryDirectory(prefix="codex-toolkit-preflight-") as temp:
        root = Path(temp)
        for task in tasks:
            work = root / task
            make_fixture(work)
            before = verify_details(work, task)
            if before["verification_issue"] or not before["regression_passed"] or before["task_passed"]:
                raise RuntimeError(f"{task}: initial fixture check failed: {before}")
            if task == "copy":
                path = work / "src/editor.html"
                path.write_text(FIXTURE["src/editor.html"].replace(">Save<", ">Export video<"))
            elif task == "bug":
                path = work / "src/price.js"
                path.write_text(FIXTURE["src/price.js"].replace("subtotal - discount", "Math.max(0, subtotal - discount)"))
            else:
                path = work / "src/timeline.js"
                path.write_text(FIXTURE["src/timeline.js"] + """
export function activeShot(shots, time) {
  if (time < 0) return null;
  let end = 0;
  for (const shot of shots) {
    end += shot.duration;
    if (time < end) return shot;
  }
  return null;
}
""")
            after = verify_details(work, task)
            if after["acceptance_passed"] is not True:
                raise RuntimeError(f"{task}: known-correct fixture rejected: {after}")
            print(f"Preflight passed: {task} (negative and positive controls; no Codex usage)", flush=True)


def changes(work):
    # git status records added/modified/deleted files, even when an agent stages them.
    # Compare working tree with the initial tracked snapshot; use a non-mutating check
    # for new files, plus the known fixture hashes by content.
    changed = {p for p, body in FIXTURE.items() if not (work / p).is_file() or
               (work / p).read_bytes() != body.encode()}
    for path in work.rglob("*"):
        if path.is_file() and ".git" not in path.relative_to(work).parts:
            name = path.relative_to(work).as_posix()
            if name not in FIXTURE:
                changed.add(name)
    tests = {p for p in changed if p.startswith("tests/") or re.search(r"\.(?:test|spec)\.[cm]?[jt]sx?$", p)}
    return sorted(changed), sorted(tests)


def added_test_cases(work, tests):
    # Heuristic for the Node test style used by this fixture, not a semantic count.
    pattern = r"\b(?:test|it)\s*\("
    added = 0
    for path in tests:
        before = len(re.findall(pattern, FIXTURE.get(path, "")))
        target = work / path
        after = len(re.findall(pattern, target.read_text(errors="replace"))) if target.is_file() else 0
        added += max(0, after-before)
    return added


def failure_kind(code, timed_out, err, metrics):
    if timed_out:
        return "timeout"
    low = err.lower()
    if "bwrap" in low or "read-only file system" in low or "failed to initialize" in low:
        return "session-initialization"
    if "authentication" in low or "unauthorized" in low or "not logged in" in low:
        return "authentication"
    if code:
        return "codex-exit"
    if not metrics["turn_completed"] or metrics["usage"] is None:
        return "missing-completed-turn-or-usage"
    return None


def prepare_home(home, arm, source, model, effort):
    home.mkdir(mode=0o700)
    auth = source / "auth.json"
    if auth.is_file():
        # Reuse the local login without inspecting secret values. Temporary copy is
        # private and removed with the run directory. No user-config migration.
        shutil.copyfile(auth, home / "auth.json")
        (home / "auth.json").chmod(0o600)
    (home / "config.toml").write_text(
        f"model = {json.dumps(model)}\nmodel_reasoning_effort = {json.dumps(effort)}\n"
        "approval_policy = \"never\"\n[agents]\nenabled = false\n")
    if arm == "toolkit":
        shutil.copyfile(ROOT / "config/AGENTS.md", home / "AGENTS.md")
        shutil.copytree(ROOT / "agents", home / "agents")


def run_one(run_dir, task, arm, repetition, opts, auth_source):
    work, home = run_dir / "fixture", run_dir / "home"
    run_dir.mkdir()
    make_fixture(work)
    prepare_home(home, arm, auth_source, opts.model, opts.effort)
    env = {**os.environ, "CODEX_HOME": str(home)}
    args = ["codex", "exec", "--ephemeral", "--json", "--sandbox", "workspace-write",
            "--model", opts.model, "-c", "model_reasoning_effort=" + json.dumps(opts.effort), TASKS[task]]
    start = time.monotonic()
    code, out, err, timeout = call(args, cwd=work, env=env, timeout=opts.timeout)
    elapsed = round(time.monotonic() - start, 2)
    metrics = parse_events(out)
    files, tests = changes(work)
    operational = code == 0 and not timeout and metrics["turn_completed"] and metrics["usage"] is not None
    verification = (verify_details(work, task) if operational else
                    {"task_passed": None, "regression_passed": None,
                     "verification_issue": None, "acceptance_passed": None})
    return {"task": task, "arm": arm, "repetition": repetition, "seconds": elapsed,
            "exit_code": code, "timeout": timeout, "operational": operational,
            **verification,
            "failure_kind": (verification["verification_issue"] if operational else
                             failure_kind(code, timeout, err, metrics)),
            "changed_files": files, "test_files_changed": tests,
            "test_cases_added_estimate": added_test_cases(work, tests),
            "unexpected_product_files": [p for p in files if p != EXPECTED_FILES[task] and p not in tests],
            **metrics}


def summary(rows):
    paired = defaultdict(dict)
    for row in rows:
        paired[(row["task"],row["repetition"])][row["arm"]] = row
    outcomes = []
    for (task, repetition), pair in paired.items():
        a, b = pair.get("baseline"), pair.get("toolkit")
        if not a or not b or not all(x["operational"] and not x.get("verification_issue") for x in (a,b)):
            status = "invalid"
        elif not all(x["acceptance_passed"] for x in (a,b)):
            status = "quality-not-matched"
        else:
            status = "matched-pass"
        record = {"task": task, "repetition": repetition, "status": status}
        if status == "matched-pass":
            totals = [x["usage"]["input_tokens"] + x["usage"]["output_tokens"] for x in (a,b)]
            record.update(baseline_tokens=totals[0], toolkit_tokens=totals[1],
                          token_delta_percent=round(100*(totals[1]-totals[0])/totals[0],2) if totals[0] else None)
        outcomes.append(record)
    matched = [o for o in outcomes if o["status"] == "matched-pass"]
    baseline, toolkit = (sum(o[k] for o in matched) for k in ("baseline_tokens","toolkit_tokens"))
    per_arm = {}
    for arm in ("baseline","toolkit"):
        group = [r for r in rows if r["arm"] == arm]
        completed = [r for r in group if r["operational"]]
        per_arm[arm] = {"attempted": len(group), "operational": len(completed),
                        "acceptance_passes": sum(r["acceptance_passed"] is True for r in group),
                        "test_files_changed": sum(len(r["test_files_changed"]) for r in completed),
                        "test_cases_added_estimate": sum(r["test_cases_added_estimate"] for r in completed),
                        "test_commands": sum(r["test_commands"] for r in completed),
                        "elapsed_seconds": round(sum(r["seconds"] for r in completed),2)}
    return {"pairs": outcomes, "per_arm": per_arm, "matched_pairs": len(matched), "total_pairs": len(outcomes),
            "matched_baseline_tokens": baseline if matched else None,
            "matched_toolkit_tokens": toolkit if matched else None,
            "matched_token_delta_percent": round(100*(toolkit-baseline)/baseline,2) if baseline else None,
            "quality_caveat": "Only matched acceptance passes enter token comparison; check each arm's failure rate and inspect diffs."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="start real Codex requests using your login; otherwise print the plan")
    mode.add_argument("--self-check", action="store_true", help="validate independent acceptance checks without Codex requests")
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--effort", choices=["low","medium","high","xhigh"], default="medium")
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--tasks", nargs="+", choices=list(TASKS), default=list(TASKS))
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--auth-home", type=Path, default=Path(os.environ.get("CODEX_HOME",Path.home()/".codex")))
    parser.add_argument("--output", type=Path, default=ROOT / ".benchmark-results" / "latest.json")
    opts = parser.parse_args()
    if not 1 <= opts.repetitions <= 10 or opts.timeout < 1:
        parser.error("repetitions must be 1–10; timeout must be positive")
    opts.tasks = list(dict.fromkeys(opts.tasks))
    rng = random.Random(opts.seed)
    plan = []
    for rep in range(1,opts.repetitions+1):
        for task in opts.tasks:
            arms = ["baseline","toolkit"]
            rng.shuffle(arms)
            plan.extend((task,arm,rep) for arm in arms)
    print(f"{len(plan)} real requests if run; {opts.model} / {opts.effort}, paired with agents disabled in both arms.")
    for task,arm,rep in plan:
        print(f"{rep}: {task} / {arm}")
    if not opts.run and not opts.self_check:
        print("Plan only. Add --run to use Codex or --self-check to verify the runner locally.")
        return
    for binary in ("git", "node") + (("codex",) if opts.run else ()):
        if not shutil.which(binary):
            parser.error(f"{binary} is required")
    # Node 22+ permission mode supports independent acceptance checks.
    node_version = call(["node","--version"])[1].strip()
    if int(node_version.split(".")[0].lstrip("v")) < 22:
        parser.error("Node.js 22+ required for benchmark acceptance checks")
    try:
        preflight(opts.tasks)
    except (RuntimeError, OSError) as error:
        parser.error(f"Preflight failed; no Codex requests started: {error}")
    if opts.self_check:
        print("All selected acceptance checks passed. Zero Codex requests.")
        return
    auth_source = opts.auth_home.expanduser()
    if not (auth_source/"auth.json").is_file() and not os.environ.get("OPENAI_API_KEY"):
        parser.error("No file-backed Codex login or API key in environment. Use a separately authenticated Codex home with --auth-home.")
    output = opts.output.expanduser().resolve()
    output.parent.mkdir(parents=True,exist_ok=True)
    rows=[]
    metadata={"model":opts.model,"effort":opts.effort,"seed":opts.seed,"repetitions":opts.repetitions,
              "delegation":"disabled in both arms","node_version":node_version,
              "codex_version":call(["codex","--version"])[1].strip(),
              "scope":"synthetic CLI tasks; not native VS Code end-to-end"}
    with tempfile.TemporaryDirectory(prefix="codex-toolkit-benchmark-") as temp:
        for i,(task,arm,rep) in enumerate(plan):
            print(f"Running {i+1}/{len(plan)}: {task} / {arm}",flush=True)
            row=run_one(Path(temp).resolve()/str(i),task,arm,rep,opts,auth_source)
            rows.append(row)
            report={"metadata":metadata,"runs":rows,"summary":summary(rows),
                    "planned_runs":len(plan),"complete":len(rows)==len(plan)}
            output.write_text(json.dumps(report,indent=2)+"\n")
            print({k:row[k] for k in ("operational","acceptance_passed","task_passed","regression_passed","verification_issue","failure_kind","usage","seconds","test_files_changed","test_cases_added_estimate","test_commands")},flush=True)
            # If session startup fails, do not burn credits on subsequent runs.
            if not row["operational"] or row["verification_issue"]:
                print("Run failed, usage missing, or verifier infrastructure failed; stopping. Partial report is NOT proof of savings.")
                break
    print(f"Report: {output}")
    print(json.dumps(summary(rows),indent=2))


if __name__ == "__main__":
    main()
