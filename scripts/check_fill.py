#!/usr/bin/env python3
"""Check eval_uplift.py's --fill without running a model.

A stand-in `claude` writes one-run results and fails every third call in the first pass, which leaves a
shortfall. Two more --fill passes with the same --tag must fill exactly that shortfall without rewriting
any result, and runs.jsonl must match the result files one to one.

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
SKILL = "adr-recorder"  # two cases, so four case/arm pairs and 12 runs at --runs 3

FAKE = r'''#!/usr/bin/env python3
import datetime, json, os, sys, tempfile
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
trace.write_text(json.dumps({"type": "result", "result": f"call {n}", "num_turns": 1}) + "\n")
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
    out = work / "out"
    env = dict(os.environ, PATH=f"{work / 'bin'}:{os.environ['PATH']}", FAKE_STATE=str(work / "calls"))

    def fill(fail_every):
        p = subprocess.run([sys.executable, str(ROOT / "scripts" / "eval_uplift.py"), "run", str(out), "--skills",
                            SKILL, "--runs", "3", "--fill", "--tag", "t", "--parallel", "1"], cwd=ROOT,
                           capture_output=True, text=True, env=dict(env, FAKE_FAIL_EVERY=str(fail_every)))
        if p.returncode:
            sys.exit(p.stdout + p.stderr)
        return int(p.stdout.split(" runs to go")[0].split()[-1])

    def state():
        recs = [json.loads(l) for l in (out / "runs.jsonl").read_text().splitlines()] if (out / "runs.jsonl").exists() else []
        files = sorted(str(f.relative_to(out)) for f in (out / SKILL).glob("*.json"))
        return recs, files, {f: hashlib.sha256((out / f).read_bytes()).hexdigest() for f in files}

    todo1 = fill(3)
    recs1, files1, hash1 = state()
    todo2 = fill(0)
    recs2, files2, hash2 = state()
    todo3 = fill(0)
    recs3, files3, _ = state()
    per = Counter((r["case"], r["arm"]) for r in recs3 if not r["invalid"])
    srcs = Counter(r["src"] for r in recs3)
    checks = {
        f"pass 1 ran 12 and left {12 - len(recs1)} short": todo1 == 12 and len(recs1) < 12,
        "pass 2 ran exactly the shortfall": todo2 == 12 - len(recs1),
        "no result from pass 1 was rewritten": all(hash2.get(f) == h for f, h in hash1.items()),
        "every case and arm has exactly 3 runs": len(per) == 4 and set(per.values()) == {3},
        "pass 3 had nothing to run": todo3 == 0 and files3 == files2 and len(recs3) == len(recs2),
        "one record per result file": sorted(srcs) == files3 and set(srcs.values()) == {1},
        "every record's trace exists": all((out / r["trace"]).exists() for r in recs3),
    }
    for name, ok in checks.items():
        print("PASS" if ok else "FAIL", name)
    sys.exit(0 if all(checks.values()) else 1)


if __name__ == "__main__":
    main()
