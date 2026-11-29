#!/usr/bin/env python3
"""Check eval_uplift.py's --fill without running a model.

A stand-in `claude` writes one-run results and fails every third call in the first pass, which leaves a
shortfall. Two more --fill passes with the same --tag must fill exactly that shortfall without rewriting
any result, and runs.jsonl must match the result files one to one. Then:

- an excluded.jsonl row for one case, arm and tag makes the next --fill with that tag run exactly those
  runs again, and the pass after it run nothing;
- a ledger carried over from before 59847ec (keys `skill/arm/tag`) still gets one line per new result file;
- a run that sees the seven-day window at --stop-at stops the fill with exit 3, and --stop-at-weekly raises
  that limit for the seven-day window alone.

  python3 scripts/check_fill.py
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = "adr-recorder"
CASES = ["adr-recorder--repo-adr", "adr-recorder--trivial"]  # four case/arm pairs, 12 runs at --runs 3

FAKE = r'''#!/usr/bin/env python3
import datetime, json, os, sys, tempfile, time
from pathlib import Path
args = sys.argv[1:]
case, out = args[args.index("--case") + 1], Path(args[args.index("--json") + 1])
counter = Path(os.environ["FAKE_STATE"])
n = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(n))
every = int(os.environ.get("FAKE_FAIL_EVERY", "0"))
if every and n % every == 0:
    sys.exit("fake failure")
trace = Path(tempfile.mkdtemp(prefix="fake-trace-")) / "trace.jsonl"
events = [{"type": "result", "result": f"call {n}", "num_turns": 1}]
if os.environ.get("FAKE_SEVEN_DAY"):
    soon = time.time() + 3600
    events.insert(0, {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {
        "five_hour": {"utilization": 0.1, "resetsAt": soon},
        "seven_day": {"utilization": float(os.environ["FAKE_SEVEN_DAY"]), "resetsAt": soon}}}})
trace.write_text("".join(json.dumps(e) + "\n" for e in events))
run = {"score": 1, "turns": 1, "costUsd": 0.01, "judgeCostUsd": 0, "durationSeconds": 1, "error": None,
       "startedAt": datetime.datetime.now().isoformat(), "tracePath": str(trace),
       "graders": [{"name": "g", "passed": True, "weight": 1}]}
out.write_text(json.dumps({"costUsd": 0.01, "cases": [{"name": case, "arms": {"with": [run]}}]}))
'''


def main():
    work = Path(tempfile.mkdtemp(prefix="check-fill-"))
    (work / "bin").mkdir()
    (work / "bin" / "claude").write_text(FAKE)
    (work / "bin" / "claude").chmod(0o755)
    env = dict(os.environ, PATH=f"{work / 'bin'}:{os.environ['PATH']}", FAKE_STATE=str(work / "calls"))
    sys.path.insert(0, str(ROOT / "scripts"))
    import eval_uplift

    def fill(out, fail_every=0, seven_day=None, *args):
        extra = {"FAKE_SEVEN_DAY": str(seven_day)} if seven_day else {}
        p = subprocess.run([sys.executable, str(ROOT / "scripts" / "eval_uplift.py"), "run", str(out), "--skills",
                            SKILL, "--cases", ",".join(CASES), "--runs", "3", "--fill", "--tag", "t", "--parallel", "1", *args],
                           cwd=ROOT, capture_output=True, text=True,
                           env=dict(env, FAKE_FAIL_EVERY=str(fail_every), **extra))
        if p.returncode not in (0, 3):  # 3: stopped at --stop-at
            sys.exit(p.stdout + p.stderr)
        return int(p.stdout.split(" runs to go")[0].split()[-1]), p.returncode

    def state(out):
        recs = [json.loads(l) for l in (out / "runs.jsonl").read_text().splitlines()] if (out / "runs.jsonl").exists() else []
        files = sorted(str(f.relative_to(out)) for f in (out / SKILL).glob("*.json"))
        return recs, files, {f: hashlib.sha256((out / f).read_bytes()).hexdigest() for f in files}

    out = work / "out"
    out.mkdir()
    # a ledger from before 59847ec paid one result file per skill, arm and tag under "skill/arm/tag"
    (out / "ledger.jsonl").write_text("".join(json.dumps({"what": f"{SKILL}/{arm}/t", "cost": 0}) + "\n"
                                              for arm in ("with", "ablated")))
    todo1, _ = fill(out, 3)
    recs1, files1, hash1 = state(out)
    todo2, _ = fill(out)
    recs2, files2, hash2 = state(out)
    todo3, _ = fill(out)
    recs3, files3, _ = state(out)
    per = Counter((r["case"], r["arm"]) for r in recs3 if not r["invalid"])
    srcs = Counter(r["src"] for r in recs3)

    (out / "excluded.jsonl").write_text(json.dumps({"case": CASES[0], "arm": "with", "tag": "t", "reason": "test"}) + "\n")
    todo4, _ = fill(out)
    todo5, _ = fill(out)
    recs5, files5, _ = state(out)
    valid = eval_uplift.valid_runs(out)
    paid = Counter(json.loads(l)["what"] for l in (out / "ledger.jsonl").read_text().splitlines())

    stopped = work / "stopped"
    todo6, code6 = fill(stopped, seven_day=0.85)
    recs6, _, _ = state(stopped)
    allowed = work / "allowed"
    todo7, code7 = fill(allowed, 0, 0.85, "--stop-at-weekly", "0.9")
    recs7, _, _ = state(allowed)

    checks = {
        f"pass 1 ran 12 and left {12 - len(recs1)} short": todo1 == 12 and len(recs1) < 12,
        "pass 2 ran exactly the shortfall": todo2 == 12 - len(recs1),
        "no result from pass 1 was rewritten": all(hash2.get(f) == h for f, h in hash1.items()),
        "every case and arm has exactly 3 runs": len(per) == 4 and set(per.values()) == {3},
        "pass 3 had nothing to run": todo3 == 0 and files3 == files2 and len(recs3) == len(recs2),
        "one record per result file": sorted(srcs) == files3 and set(srcs.values()) == {1},
        "every record's trace exists": all((out / r["trace"]).exists() for r in recs3),
        "after excluding one case and arm by tag, the same tag refilled exactly 3": todo4 == 3,
        "and the pass after it had nothing to run": todo5 == 0,
        "every case and arm again counts 3 valid runs": len(valid) == 4 and set(valid.values()) == {3},
        "only --cases ran": {r["case"] for r in recs5} == set(CASES),
        "every result file is paid once, next to the old keys": all(paid[f] == 1 for f in files5),
        "the seven-day window at 85% stopped the fill after one run": code6 == 3 and todo6 == 12 and len(recs6) == 1,
        "with --stop-at-weekly 0.9 it ran all 12": code7 == 0 and todo7 == 12 and len(recs7) == 12,
    }
    for name, ok in checks.items():
        print("PASS" if ok else "FAIL", name)
    sys.exit(0 if all(checks.values()) else 1)


if __name__ == "__main__":
    main()
