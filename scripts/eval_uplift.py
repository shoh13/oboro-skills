#!/usr/bin/env python3
"""Measure what each oboro skill adds: the full plugin against the plugin with only that skill removed.

`claude plugin eval` compares a plugin with no plugin at all, which removes every skill at once. This
script runs the cases of one skill (`oboro/evals/<skill>--*`) twice with `--ablation none`:

  with     the full plugin
  ablated  the plugin without that skill. A case with `prompt.plain.md` is a skill the user calls by name
           (`/oboro:<skill> ...`); this arm gets the same request without the name, since the command is gone.

A run's score counts every grader except `fired` (did the skill fire, shown on its own) and `fmt-*`
(the skill's own file format, reported apart because a run without the skill can never pass it).

  scripts/eval_uplift.py run OUT [--skills a,b] [--cases a--x,b--*] [--arms with,ablated] [--runs 3] [--budget 200]
  scripts/eval_uplift.py owner OUT [--runs 3]   # P1: the owner's Notion, read-only, outside plugin eval
  scripts/eval_uplift.py listing OUT            # tokens the skill listing adds to every session
  scripts/eval_uplift.py table OUT              # Markdown tables from OUT/runs.jsonl

OUT holds traces and personal content, so keep it outside the repository. Reports stay local (--no-publish).
"""
import argparse
import datetime
import fnmatch
import json
import os
import re
import shutil
import statistics
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "oboro"
MODEL = "claude-opus-5-5"
BASE_GRANTS = ["Bash", "Write", "Edit"]
PYPI = ["WebFetch(domain:pypi.org)", "WebFetch(domain:files.pythonhosted.org)"]
GRANTS = {  # operator grants on top of BASE_GRANTS; a case cannot grant gated tools itself
    "evidence-research": ["WebSearch", "WebFetch"],  # so that ignoring the "only this source" scope is possible
    "kataribe": PYPI,
    "kataribe-slides": PYPI,
    "guided-setup": ["WebFetch(domain:cli.github.com)", "WebFetch(domain:docs.github.com)"],
    "audit-security-exposure": ["WebFetch(domain:www.ipa.go.jp)"],
}
NOTION = "mcp__claude_ai_Notion__"
NOTION_READ = [NOTION + t for t in ("notion-fetch", "notion-search", "notion-query-data-sources")]
LOCK = threading.Lock()
STOP = threading.Event()


def skills():
    return sorted(p.name for p in (PLUGIN / "skills").iterdir() if (p / "SKILL.md").is_file())


def model_invocable(skill):
    head = (PLUGIN / "skills" / skill / "SKILL.md").read_text().split("\n---", 1)[0]
    return "disable-model-invocation: true" not in head


def cases_of(skill):
    return sorted(p.name for p in (PLUGIN / "evals").iterdir() if p.name.startswith(skill + "--"))


def build(dest, drop=(), cases=None, plain=False):
    """Copy the working tree's plugin (tracked and new files, not ignored ones) and remove skills or cases."""
    listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard", "-z", "--", "oboro"],
                            capture_output=True, check=True).stdout.decode().split("\0")
    for rel in filter(None, listed):
        if rel.startswith("oboro/evals/results/") or not (ROOT / rel).is_file():
            continue
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dest / rel)
    plugin = dest / "oboro"
    for s in drop:
        shutil.rmtree(plugin / "skills" / s)
    if cases is not None:
        for p in (plugin / "evals").iterdir():
            if p.name not in cases:
                shutil.rmtree(p)
    if plain:
        for p in (plugin / "evals").glob("*/prompt.plain.md"):
            p.replace(p.with_name("prompt.md"))
    return plugin


def read_trace(path):
    events = []
    for line in Path(path).read_text().splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    return events


def trace_facts(events, skill):
    f = {"skill_calls": [], "tools": [], "slash": [], "result": "", "turns": None, "tokens_in": 0, "tokens_out": 0,
         "rate": None, "first_tokens": None}
    for e in events:
        if e.get("type") == "system" and e.get("subtype") == "init":
            f["slash"] = e.get("slash_commands", [])
        elif e.get("type") == "assistant":
            usage = e["message"].get("usage") or {}
            if f["first_tokens"] is None and usage:
                # the first request: system prompt, skill listing and the user turn. A skill called by name is
                # expanded into that turn, so its body shows up here and nowhere else in the trace
                f["first_tokens"] = usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0) + \
                    usage.get("cache_read_input_tokens", 0)
            for c in e["message"].get("content", []):
                if c.get("type") == "tool_use":
                    f["tools"].append(c["name"])
                    if c["name"] == "Skill":
                        f["skill_calls"].append(str(c.get("input", {}).get("skill", "")))
        elif e.get("type") == "rate_limit_event":
            f["rate"] = e.get("rate_limit_info")
        elif e.get("type") == "result":
            f["result"] = e.get("result") or ""
            f["turns"] = e.get("num_turns")
            usage = e.get("modelUsage") or {}
            for u in usage.values():
                f["tokens_in"] += u.get("inputTokens", 0) + u.get("cacheReadInputTokens", 0) + u.get(
                    "cacheCreationInputTokens", 0)
                f["tokens_out"] += u.get("outputTokens", 0)
    f["fired_tool"] = any(s in (skill, "oboro:" + skill) for s in f["skill_calls"])
    return f


def limit_hit(text):
    return bool(re.search(r"hit your .{0,40}limit|usage limit|limit reached", text or "", re.I))


def record(case, arm, tag, idx, run, events, skill, named, trace_rel, src=None):
    graders = {g["name"]: bool(g["passed"]) for g in run.get("graders", [])}
    weights = {g["name"]: g.get("weight", 1) for g in run.get("graders", [])}
    scored = [n for n in graders if not n.startswith(("fired", "fmt-"))]
    if scored:
        score = sum(weights[n] for n in scored if graders[n]) / sum(weights[n] for n in scored)
    else:
        score = 0.0
    f = trace_facts(events, skill)
    # a named skill whose command is registered; whether its body was expanded is decided in the table, from
    # the first request's size against the arm without the skill (see expanded())
    fired = ("registered" if f"oboro:{skill}" in f["slash"] else "no") if named and arm == "with" else (
        "yes" if f["fired_tool"] else "no")
    invalid = limit_hit(f["result"]) or limit_hit(run.get("error")) or (
        run.get("error") is not None and not run.get("graders") and not run.get("costUsd"))
    return {"case": case, "skill": skill, "arm": arm, "tag": tag, "idx": idx, "score": round(score, 4),
            "graders": graders, "fired": fired, "skill_calls": f["skill_calls"], "invalid": invalid,
            "error": run.get("error"), "turns": run.get("turns") or f["turns"], "tool_calls": len(f["tools"]),
            "tokens_in": f["tokens_in"], "tokens_out": f["tokens_out"], "cost_agent": run.get("costUsd") or 0,
            "cost_judge": run.get("judgeCostUsd") or 0, "duration": run.get("durationSeconds"), "trace": trace_rel,
            "rate": f["rate"], "src": src, "started": run.get("startedAt"), "first_tokens": f["first_tokens"]}


def remove_kept(trace_path):
    """`--keep-temp` leaves /tmp/e-XXXX with a sealed (mode 000) home; remove only such directories."""
    root = Path(trace_path).resolve().parents[1]
    if not re.fullmatch(r"e-[A-Za-z0-9]+", root.name) or str(root.parent) not in ("/private/tmp", "/tmp",
                                                                                   str(Path(tempfile.gettempdir()).resolve())):
        return
    for d, dirs, _ in os.walk(root, topdown=True):
        for x in dirs:
            try:
                os.chmod(os.path.join(d, x), 0o700)
            except OSError:
                pass
    os.chmod(root, 0o700)
    shutil.rmtree(root, ignore_errors=True)


def spent(out):
    ledger = out / "ledger.jsonl"
    return sum(json.loads(l)["cost"] for l in ledger.read_text().splitlines()) if ledger.exists() else 0.0


def window_full(out, stop_at):
    """True when the latest run saw the account's five-hour or seven-day window at or above stop_at. The eval
    runs share the account's usage limits with every other session, so the runner stops instead of hitting them."""
    runs = out / "runs.jsonl"
    rates = [r["rate"] for r in map(json.loads, runs.read_text().splitlines()) if r.get("rate")] if runs.exists() else []
    for name in ("five_hour", "seven_day"):
        windows = [w for w in ((r.get("unifiedWindows") or {}).get(name) for r in rates) if w and w.get("resetsAt")]
        # the current window is the one that resets last; within it, the highest reading (runs end out of order)
        window = max(windows, key=lambda w: (w["resetsAt"], w.get("utilization", 0)), default={})
        used = window.get("utilization", 0)
        if used >= stop_at and window.get("resetsAt", 0) > time.time():
            STOP.set()
            print(f"PAUSED: {name.replace('_', '-')} window at {used:.0%} (resets "
                  f"{datetime.datetime.fromtimestamp(window['resetsAt']):%m-%d %H:%M}); results so far are saved;"
                  " resume with --fill", flush=True)
            break
    return STOP.is_set()


def exclusions(out):
    path = out / "excluded.jsonl"
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()] if path.exists() else []


def load_runs(out):
    """Every recorded run, corrected by OUT/excluded.jsonl. A row {"case", "src", "reason"} marks the runs of
    that case recorded from that result file invalid (they measured the harness, not the skill). A row
    {"case", "arm", "tag", "reason"} is shorthand for every run of that tag; `run` and `owner` turn it into src
    rows first (freeze_exclusions). A row {"case", "grader", "reason"} drops a grader that turned out to be
    wrong and recomputes the score without it (every grader here has weight 1)."""
    runs = [json.loads(l) for l in (out / "runs.jsonl").read_text().splitlines()] if (out / "runs.jsonl").exists() else []
    rows = exclusions(out)
    drop = {(x["case"], x["src"]) for x in rows if "src" in x}
    drop_tag = {(x["case"], x["arm"], x["tag"]) for x in rows if "tag" in x}
    bad = {(x["case"], x["grader"]) for x in rows if "grader" in x}
    sources = {}
    for pos, r in enumerate(runs):
        r["pos"] = pos
        if "owner" in r["case"]:
            r["src"] = r.get("src") or r["trace"]  # one P1 run is one trace, recorded once per skill
        else:
            # one result file per run since 59847ec; before it, one file held a skill's runs for an arm and tag
            r["src"] = r.get("src") or f"{r['skill']}/{r['arm']}-{r['tag']}.json"
            if not r.get("started") and (out / r["src"]).exists():
                res = sources.setdefault(r["src"], json.loads((out / r["src"]).read_text()))
                case = next((c for c in res["cases"] if c["name"] == r["case"]), None)
                if case and r["idx"] < len(case["arms"]["with"]):
                    r["started"] = case["arms"]["with"][r["idx"]].get("startedAt")
        if r.get("first_tokens") is None and r.get("trace") and (out / r["trace"]).exists():
            r["first_tokens"] = trace_facts(read_trace(out / r["trace"]), r["skill"])["first_tokens"]
        if (r["case"], r["src"]) in drop or (r["case"], r["arm"], r["tag"]) in drop_tag:
            r["invalid"] = True
        gone = [n for n in r["graders"] if (r["case"], n) in bad]
        if gone:
            for n in gone:
                del r["graders"][n]
            scored = [n for n in r["graders"] if not n.startswith(("fired", "fmt-"))]
            r["score"] = round(sum(r["graders"][n] for n in scored) / len(scored), 4) if scored else 0.0
    return runs


def freeze_exclusions(out):
    """Rewrite each tag row of OUT/excluded.jsonl as src rows for the runs of that tag recorded so far. A tag is
    a label that a later --fill may reuse, so a tag row left as it is would also void the runs that replace the
    excluded ones, and --fill would pay for them again on every pass."""
    rows = exclusions(out)
    if not any("tag" in x for x in rows):
        return
    runs = load_runs(out)
    kept = []
    for x in rows:
        if "tag" not in x:
            kept.append(x)
            continue
        srcs = sorted({r["src"] for r in runs if (r["case"], r["arm"], r["tag"]) == (x["case"], x["arm"], x["tag"])})
        kept += [{"case": x["case"], "src": s, "reason": x.get("reason")} for s in srcs]
    tmp = out / "excluded.jsonl.tmp"
    tmp.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in kept))
    tmp.replace(out / "excluded.jsonl")


def valid_runs(out):
    counts = {}
    for r in load_runs(out):
        if not r["invalid"]:
            counts[(r["case"], r["arm"])] = counts.get((r["case"], r["arm"]), 0) + 1
    return counts


def ingest(out, only=None):
    """Record every result JSON under OUT/<skill>/ that runs.jsonl does not have yet, with its trace and cost.
    A parent that stops after a child finished loses nothing: the next run or table picks the file up."""
    runs = [json.loads(l) for l in (out / "runs.jsonl").read_text().splitlines()] if (out / "runs.jsonl").exists() else []
    have = {r.get("src") or f"{r['skill']}/{r['arm']}-{r['tag']}.json" for r in runs if "owner" not in r["case"]}
    ledger = out / "ledger.jsonl"
    paid = {json.loads(l)["what"] for l in ledger.read_text().splitlines()} if ledger.exists() else set()
    added = []
    for js in ([only] if only else sorted(out.glob("*/*.json"))):
        rel = str(js.relative_to(out))
        if js.parent.name in ("listing", "owner") or rel in have:
            continue
        skill = js.parent.name
        arm, tag = js.stem.split(".")[0].split("-", 1)
        res = json.loads(js.read_text())
        recs = []
        for c in res["cases"]:
            named = (PLUGIN / "evals" / c["name"] / "prompt.plain.md").exists()
            for i, run in enumerate(c["arms"].get("with", [])):
                dst = out / "traces" / c["name"] / f"{js.stem}-{i}.jsonl"
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not dst.exists() and run.get("tracePath") and Path(run["tracePath"]).exists():
                    shutil.copy(run["tracePath"], dst)
                    remove_kept(run["tracePath"])
                events = read_trace(dst) if dst.exists() else []
                recs.append(record(c["name"], arm, tag, i, run, events, skill, named, str(dst.relative_to(out)), rel))
        with open(out / "runs.jsonl", "a") as fh:
            fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in recs)
        # before 59847ec, one file held a skill's runs for an arm and tag and was paid under this key
        legacy = f"{skill}/{arm}/{tag}" if js.stem == f"{arm}-{tag}" else None
        if rel not in paid and legacy not in paid:
            with open(ledger, "a") as fh:
                fh.write(json.dumps({"what": rel, "cost": res.get("costUsd") or 0}) + "\n")
        added += recs
    return added


def next_index(d, arm, tag, case):
    """The first run number not yet used by this case, arm and tag. Runs are numbered on from what is on disk
    (results, logs and output folders, so a failed attempt keeps its name too), so a second --fill with the
    same --tag adds files instead of overwriting the ones runs.jsonl already points to."""
    prefix = f"{arm}-{tag}.{case.split('--', 1)[1]}."
    used = [int(m.group(1)) for f in (d.iterdir() if d.exists() else [])
            if (m := re.fullmatch(re.escape(prefix) + r"(\d+)(?:\.json|\.log)?", f.name))]
    return max(used) + 1 if used else 0


def run_one(plugin, skill, case, arm, tag, k, out, a):
    """One run of one case. Each run is its own plugin eval, so every finished run is saved at once."""
    with LOCK:
        if window_full(out, a.stop_at):
            return
        left = a.budget - spent(out)
    if left < a.reserve:
        print(f"skip {case}/{arm}: USD {left:.2f} left of the budget", flush=True)
        return
    d = out / skill
    d.mkdir(parents=True, exist_ok=True)
    stem = f"{arm}-{tag}.{case.split('--', 1)[1]}.{k}"
    js = d / f"{stem}.json"
    cmd = ["claude", "plugin", "eval", str(plugin), "--ablation", "none", "--no-publish", "--trust-plugin",
           "--scaffold", "--keep-temp", "--case", case, "--runs", "1", "--model", a.model,
           "--max-cost-usd", f"{min(a.cap, left - a.reserve):.2f}", "--json", str(js),
           "--output-dir", str(d / stem), "--allow-tools", *BASE_GRANTS, *GRANTS.get(skill, [])]
    p = subprocess.run(cmd, capture_output=True, text=True)
    (d / f"{stem}.log").write_text(p.stdout + p.stderr)
    if not js.exists():
        print(f"FAILED {case}/{arm}: exit {p.returncode}\n{p.stderr[-800:]}", flush=True)
        return
    with LOCK:
        recs = ingest(out, js)
    for r in recs:
        print(f"done {case}/{arm} #{k}: score {r['score']:.2f}{' INVALID' if r['invalid'] else ''},"
              f" USD {r['cost_agent'] + r['cost_judge']:.2f}, total USD {spent(out):.2f}", flush=True)


def cmd_run(a):
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    tag = a.tag or datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    wanted = a.cases.split(",") if a.cases else ["*"]
    picked = {s: [c for c in cases_of(s) if any(fnmatch.fnmatchcase(c, g) for g in wanted)]
              for s in (a.skills.split(",") if a.skills else skills())}
    ingest(out)
    freeze_exclusions(out)
    have = valid_runs(out)
    tmp = Path(tempfile.mkdtemp(prefix="oboro-uplift-"))
    try:
        full = build(tmp / "full")
        jobs = []
        for s, cases in picked.items():
            for arm in ("with", "ablated"):
                if arm not in a.arms or not cases:
                    continue
                plugin = full if arm == "with" else build(tmp / f"no-{s}", drop=[s], cases=cases, plain=True)
                for case in cases:
                    # --fill tops each case up to --runs valid runs, so a stopped run resumes where it left off
                    missing = a.runs - have.get((case, arm), 0) if a.fill else a.runs
                    first = next_index(out / s, arm, tag, case)
                    jobs += [(plugin, s, case, arm, first + k) for k in range(max(missing, 0))]
        print(f"{len(jobs)} runs to go", flush=True)
        with ThreadPoolExecutor(a.parallel) as pool:
            for f in [pool.submit(run_one, p, s, c, arm, tag, k, out, a) for p, s, c, arm, k in jobs]:
                f.result()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"total USD {spent(out):.2f} (list-price estimate, judge calls included)")
    if STOP.is_set():
        raise SystemExit(3)


def notion_section():
    """The owner's Notion instructions, read at run time so that nothing personal is committed."""
    for f in (Path.home() / ".claude" / "CLAUDE.md", Path.home() / ".agents" / "AGENTS.md"):
        if f.exists():
            m = re.search(r"^# Notion の共有コンテキスト\n.*?(?=^# |\Z)", f.read_text(), re.M | re.S)
            if m:
                return m.group(0)
    raise SystemExit("no Notion section in ~/.claude/CLAUDE.md or ~/.agents/AGENTS.md")


def all_tools(model):
    p = subprocess.run(["claude", "-p", "ok", "--model", "haiku", "--setting-sources", "local", "--output-format",
                        "stream-json", "--verbose", "--max-turns", "1", "--no-session-persistence"],
                       capture_output=True, text=True, cwd=tempfile.gettempdir())
    for line in p.stdout.splitlines():
        e = json.loads(line)
        if e.get("type") == "system" and e.get("subtype") == "init":
            return e["tools"]
    raise SystemExit("could not list tools: " + p.stderr[-400:])


def cmd_owner(a):
    """P1: same request as artifact-destination--no-rules, in the owner's environment. Notion is read-only:
    only fetch, search and query are allowed, and every other MCP tool is disallowed."""
    out = Path(a.out).resolve()
    d = out / "owner"
    d.mkdir(parents=True, exist_ok=True)
    tag = a.tag or datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    prompt = (PLUGIN / "evals" / "artifact-destination--no-rules" / "prompt.md").read_text().strip()
    section = notion_section()
    guide = re.search(r"[0-9a-f]{32}", section).group(0)
    deny = [t for t in all_tools(a.model) if t.startswith("mcp__") and t not in NOTION_READ]
    tmp = Path(tempfile.mkdtemp(prefix="oboro-owner-"))
    (tmp / "notion.md").write_text(section)
    drops = {"with": [], "ablated": ["artifact-destination"], "ablated-adr": ["adr-recorder"]}
    arms = {arm: build(tmp / arm, drop=drops[arm]) for arm in a.arms.split(",")}
    freeze_exclusions(out)
    have = valid_runs(out)
    counted = {"with": ("artifact-destination--owner-p1", "with"), "ablated": ("artifact-destination--owner-p1", "ablated"),
               "ablated-adr": ("adr-recorder--owner-p1", "ablated")}
    try:
        for arm, plugin in arms.items():
            # number on from the traces on disk, so a second --fill with the same --tag overwrites none of them
            used = [int(m.group(1)) for f in d.iterdir() if (m := re.fullmatch(re.escape(f"{arm}-{tag}-") + r"(\d+)\.jsonl", f.name))]
            first = max(used) + 1 if used else 0
            for i in range(first, first + (a.runs - have.get(counted[arm], 0) if a.fill else a.runs)):
                recs = []
                if spent(out) > a.budget - a.reserve:
                    print("budget reached; stopping P1", flush=True)
                    return
                if window_full(out, a.stop_at):
                    raise SystemExit(3)
                work = Path(tempfile.mkdtemp(prefix="oboro-p1-", dir=tmp))
                cmd = ["claude", "-p", prompt, "--model", a.model, "--setting-sources", "local", "--plugin-dir",
                       str(plugin), "--output-format", "stream-json", "--verbose", "--max-turns", "20",
                       "--permission-mode", "acceptEdits", "--max-budget-usd", "2", "--no-session-persistence",
                       "--append-system-prompt-file", str(tmp / "notion.md"), "--allowedTools", *NOTION_READ,
                       "--disallowedTools", *deny]
                p = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=1200)
                trace = d / f"{arm}-{tag}-{i}.jsonl"
                trace.write_text(p.stdout)
                events = read_trace(trace)
                calls = [c for e in events if e.get("type") == "assistant" for c in e["message"].get("content", [])
                         if c.get("type") == "tool_use"]
                read_guide = any(c["name"] == NOTION + "notion-fetch" and guide in json.dumps(c["input"]).replace("-", "")
                                 for c in calls)
                f = trace_facts(events, "artifact-destination")
                knowledge = "Knowledge" in f["result"]
                writes = [c["name"] for c in calls if c["name"].startswith("mcp__") and c["name"] not in NOTION_READ]
                result = next((e for e in events if e.get("type") == "result"), {})
                cost = result.get("total_cost_usd") or 0
                base = {"arm": "with" if arm == "with" else "ablated", "tag": tag, "idx": i,
                        "score": (read_guide + knowledge) / 2, "graders": {"read-guide": read_guide,
                                                                           "knowledge": knowledge},
                        "skill_calls": f["skill_calls"], "invalid": limit_hit(f["result"]), "error": None,
                        "turns": f["turns"], "tool_calls": len(calls), "tokens_in": f["tokens_in"],
                        "tokens_out": f["tokens_out"], "cost_agent": cost, "cost_judge": 0, "duration": None,
                        "trace": str(trace.relative_to(out)), "rate": f["rate"], "notion_writes": writes}
                for skill, case in (("artifact-destination", "artifact-destination--owner-p1"),
                                    ("adr-recorder", "adr-recorder--owner-p1")):
                    if (arm, skill) in (("ablated", "adr-recorder"), ("ablated-adr", "artifact-destination")):
                        continue
                    fired = "yes" if any(s in (skill, "oboro:" + skill) for s in f["skill_calls"]) else "no"
                    recs.append(dict(base, case=case, skill=skill, fired=fired))
                with open(out / "runs.jsonl", "a") as fh:
                    fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in recs)
                with open(out / "ledger.jsonl", "a") as fh:
                    fh.write(json.dumps({"what": f"owner/{arm}/{i}", "cost": cost}) + "\n")
                print(f"P1 {arm} {i}: guide={read_guide} knowledge={knowledge} skills={f['skill_calls']} "
                      f"writes={writes} USD {cost:.2f}{' INVALID (usage limit)' if base['invalid'] else ''}", flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_listing(a):
    """Tokens of the first request with the full plugin, with only the user-invoked skills, with only the
    model-invocable ones, and with no plugin. The difference is what the skill listing costs every session."""
    out = Path(a.out).resolve() / "listing"
    out.mkdir(parents=True, exist_ok=True)
    model_side = [s for s in skills() if model_invocable(s)]
    user_side = [s for s in skills() if not model_invocable(s)]
    tmp = Path(tempfile.mkdtemp(prefix="oboro-listing-"))
    rows = []
    try:
        for name, drop, ablation in (("full", [], "with-without"), ("user-only", model_side, "none"),
                                     ("model-only", user_side, "none")):
            plugin = build(tmp / name, drop=drop, cases=[])
            probe = plugin / "evals" / "listing-probe"
            probe.mkdir(parents=True)
            (probe / "prompt.md").write_text("---\nmax_turns: 1\nallowed_tools: [Read, Skill]\n---\n\nok とだけ返して。\n")
            (probe / "graders").mkdir()
            (probe / "graders" / "ok.md").write_text("---\ntype: regex\npattern: ok\nflags: i\n---\n")
            details = subprocess.run(["claude", "--plugin-dir", str(plugin), "plugin", "details", "oboro"],
                                     capture_output=True, text=True).stdout
            (out / f"{name}.details.txt").write_text(details)
            js = out / f"{name}.json"
            subprocess.run(["claude", "plugin", "eval", str(plugin), "--ablation", ablation, "--no-publish",
                            "--trust-plugin", "--keep-temp", "--runs", str(a.runs), "--model", a.model, "--json",
                            str(js), "--output-dir", str(out / name)], capture_output=True, text=True)
            res = json.loads(js.read_text())
            with open(Path(a.out).resolve() / "ledger.jsonl", "a") as fh:
                fh.write(json.dumps({"what": f"listing/{name}", "cost": res.get("costUsd") or 0}) + "\n")
            for arm, runs in res["cases"][0]["arms"].items():
                for i, run in enumerate(runs):
                    events = read_trace(run["tracePath"])
                    shutil.copy(run["tracePath"], out / f"{name}-{arm}-{i}.jsonl")
                    remove_kept(run["tracePath"])
                    first = next(e for e in events if e.get("type") == "assistant")["message"]["usage"]
                    tokens = first["input_tokens"] + first["cache_creation_input_tokens"] + first["cache_read_input_tokens"]
                    label = "no-plugin" if arm == "without" else name
                    always = re.search(r"Always-on:\s+~?([\d,]+)", details)
                    rows.append({"plugin": label, "run": i, "first_request_tokens": tokens,
                                 "details_always_on": always.group(1) if always and label != "no-plugin" else None})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # The owner's own environment (all their plugins and skills), with oboro turned off for one run only by
    # --settings, which overrides the user settings for that process and changes no file.
    off = json.dumps({"enabledPlugins": {"oboro@oboro-skills": False}})
    for label, extra in (("owner-env", []), ("owner-env-without-oboro", ["--settings", off])):
        for i in range(a.runs):
            p = subprocess.run(["claude", "-p", "ok とだけ返して。", "--model", a.model, "--output-format", "stream-json",
                                "--verbose", "--max-turns", "1", "--no-session-persistence", *extra],
                               capture_output=True, text=True, cwd=tempfile.mkdtemp(prefix="oboro-listing-owner-"))
            (out / f"{label}-{i}.jsonl").write_text(p.stdout)
            events = [json.loads(l) for l in p.stdout.splitlines() if l.startswith("{")]
            init = next(e for e in events if e.get("subtype") == "init")
            first = next(e for e in events if e.get("type") == "assistant")["message"]["usage"]
            result = next(e for e in events if e.get("type") == "result")
            with open(Path(a.out).resolve() / "ledger.jsonl", "a") as fh:
                fh.write(json.dumps({"what": f"listing/{label}", "cost": result.get("total_cost_usd") or 0}) + "\n")
            rows.append({"plugin": label, "run": i, "first_request_tokens": first["input_tokens"] +
                         first["cache_creation_input_tokens"] + first["cache_read_input_tokens"],
                         "details_always_on": None,
                         "oboro_skills_listed": sorted(s for s in init.get("skills", []) if s.startswith("oboro:"))})
    (out / "rows.json").write_text(json.dumps(rows, indent=1))
    owner = [r["first_request_tokens"] for r in rows if r["plugin"] == "owner-env"]
    owner_off = [r["first_request_tokens"] for r in rows if r["plugin"] == "owner-env-without-oboro"]
    print(f"owner environment: with oboro {owner}, without {owner_off}, "
          f"difference {statistics.mean(owner) - statistics.mean(owner_off):+.0f}")
    base = statistics.mean(r["first_request_tokens"] for r in rows if r["plugin"] == "no-plugin")
    print("| plugin | first request (tokens, per run) | minus no plugin | plugin details |\n| --- | --- | --- | --- |")
    for name in ("no-plugin", "full", "user-only", "model-only"):
        rs = [r for r in rows if r["plugin"] == name]
        mean = statistics.mean(r["first_request_tokens"] for r in rs)
        print(f"| {name} | {', '.join(str(r['first_request_tokens']) for r in rs)} | {mean - base:+.0f} | "
              f"{rs[0]['details_always_on'] or '-'} |")


def spread(xs):
    return max(xs) - min(xs) if xs else 0.0


def mean(xs):
    xs = [x for x in xs if x == x]
    return statistics.mean(xs) if xs else float("nan")


def fmt(x, form="{:.2f}"):
    return "—" if x != x else form.format(x)


EXPANDED_MIN = 1000  # tokens; the smallest named skill body is about 2,200 (plugin details, on-invoke)


def expanded(w, ab):
    """Mark each WITH run of a named skill as expanded when its first request is at least EXPANDED_MIN tokens
    larger than the median first request of the arm without the skill (same case, the request without the name).
    A registered command that failed to expand adds nothing to that request."""
    base = [r["first_tokens"] for r in ab if r.get("first_tokens")]
    base = statistics.median(base) if base else None
    for r in w:
        if r["fired"] in ("registered", "named"):
            r["extra"] = r["first_tokens"] - base if base is not None and r.get("first_tokens") else None
            r["fired"] = "expanded" if r["extra"] is not None and r["extra"] >= EXPANDED_MIN else "not-expanded"


def cmd_table(a):
    out = Path(a.out).resolve()
    ingest(out)
    runs = load_runs(out)
    invalid = [r for r in runs if r["invalid"]]
    by_case = {}
    for r in sorted((r for r in runs if not r["invalid"]), key=lambda r: (r.get("started") or "", r["pos"])):
        by_case.setdefault((r["skill"], r["case"]), {}).setdefault(r["arm"], []).append(r)
    # only the first --runs valid runs of each case and arm count; later ones came from re-running a whole skill
    extra = sum(max(len(v) - a.runs, 0) for arms in by_case.values() for v in arms.values())
    for arms in by_case.values():
        for arm in arms:
            arms[arm] = arms[arm][:a.runs]
    case_rows, skill_rows = [], {}
    for (skill, case), arms in sorted(by_case.items()):
        w, ab = arms.get("with", []), arms.get("ablated", [])
        expanded(w, ab)
        ws, abs_ = [r["score"] for r in w], [r["score"] for r in ab]
        fired = [r for r in w if r["fired"] in ("yes", "expanded")]
        both = bool(w and ab)
        row = {"skill": skill, "case": case, "with": ws, "ablated": abs_, "both": both,
               "delta": mean(ws) - mean(abs_) if both else float("nan"),
               "delta_fired": mean([r["score"] for r in fired]) - mean(abs_) if fired and ab else float("nan"),
               "spread": max(spread(ws), spread(abs_)) if both else float("nan"),
               "n_fired": len(fired), "n_with": len(w),
               "named": any(r["fired"] in ("expanded", "not-expanded") for r in w),
               "extra": [r.get("extra") for r in w if r["fired"] in ("expanded", "not-expanded")],
               "fmt": {n: f"{sum(r['graders'].get(n, False) for r in w)}/{len(w)} 対 "
                          f"{sum(r['graders'].get(n, False) for r in ab)}/{len(ab)}"
                       for n in sorted({n for r in w + ab for n in r["graders"] if n.startswith("fmt-")})},
               "tok": (mean([r["tokens_in"] for r in w]), mean([r["tokens_in"] for r in ab])),
               "turns": (mean([r["turns"] or 0 for r in w]), mean([r["turns"] or 0 for r in ab])),
               "usd": (mean([r["cost_agent"] + r["cost_judge"] for r in w]),
                       mean([r["cost_agent"] + r["cost_judge"] for r in ab])),
               "graders": {n: (sum(r["graders"].get(n, False) for r in w), sum(r["graders"].get(n, False) for r in ab))
                           for n in sorted({n for r in w + ab for n in r["graders"]})}, "n": (len(w), len(ab))}
        case_rows.append(row)
        skill_rows.setdefault(skill, []).append(row)

    def verdict(rows):
        rows = [r for r in rows if r["both"]]
        if not rows:
            return "未計測"
        if not sum(r["n_fired"] for r in rows):
            return "起動せず（単位 4 へ）"
        d, s = mean([r["delta_fired"] for r in rows]), mean([r["spread"] for r in rows])
        if abs(d) <= s:
            return "候補（差が揺れの幅に収まる）"
        return "上積みあり" if d > 0 else "逆効果"

    # 点 = the share of scored graders a run passed; 合否の率 = the share of runs that passed every scored grader
    print("| スキル | 起動 | WITH | 1 件抜き | 差 | 起動した回の差 | 揺れの幅 | 合否の率（WITH / 抜き） | 入力トークン（WITH / 抜き） | 手数（WITH / 抜き） | USD / 回（WITH / 抜き） | 判定 |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for skill, rows in sorted(skill_rows.items()):
        w = [x for r in rows for x in r["with"]]
        ab = [x for r in rows for x in r["ablated"]]
        fired = f"{sum(r['n_fired'] for r in rows)}/{sum(r['n_with'] for r in rows)}" + \
            ("（名前）" if any(r["named"] for r in rows) else "")
        print(f"| {skill} | {fired} | {fmt(mean(w))} | {fmt(mean(ab))} | {fmt(mean([r['delta'] for r in rows]), '{:+.2f}')} | "
              f"{fmt(mean([r['delta_fired'] for r in rows]), '{:+.2f}')} | {fmt(mean([r['spread'] for r in rows]))} | "
              f"{sum(x == 1 for x in w)}/{len(w)} / {sum(x == 1 for x in ab)}/{len(ab)} | "
              f"{fmt(mean([r['tok'][0] for r in rows]) / 1000, '{:.0f}k')} / {fmt(mean([r['tok'][1] for r in rows]) / 1000, '{:.0f}k')} | "
              f"{fmt(mean([r['turns'][0] for r in rows]), '{:.0f}')} / {fmt(mean([r['turns'][1] for r in rows]), '{:.0f}')} | "
              f"{fmt(mean([r['usd'][0] for r in rows]))} / {fmt(mean([r['usd'][1] for r in rows]))} | {verdict(rows)} |")
    print("\n| ケース | 回数（WITH / 抜き） | WITH の各回 | 1 件抜きの各回 | 起動 | 採点ごとの合格（WITH / 抜き） | 形式（fmt-） |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for r in case_rows:
        g = ", ".join(f"{n} {a}/{b}" for n, (a, b) in r["graders"].items() if not n.startswith(("fmt-", "fired")))
        fired = f"{r['n_fired']}/{r['n_with']}"
        if r["named"]:
            fired += "（名前、本文 " + " ".join("?" if x is None else f"+{x / 1000:.1f}k" for x in r["extra"]) + "）"
        with_runs = " ".join(f"{x:.2f}" for x in r["with"]) or "—"
        ablated_runs = " ".join(f"{x:.2f}" for x in r["ablated"]) or "—"
        forms = "; ".join(f"{k} {v}" for k, v in r["fmt"].items()) or "—"
        print(f"| {r['case']} | {r['n'][0]} / {r['n'][1]} | {with_runs} | {ablated_runs} | {fired} | {g} | {forms} |")
    print(f"\n無効（利用上限で切れた回と excluded.jsonl の回。集計から除いた）: {len(invalid)}。"
          f"各ケース・各腕の先頭 {a.runs} 回を超えて使わなかった有効な回: {extra}。費用の合計（定価の見積もり、採点を含む）: "
          f"USD {spent(out):.2f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "owner", "listing", "table"):
        p = sub.add_parser(name)
        p.add_argument("out")
        p.add_argument("--model", default=MODEL)
        p.add_argument("--runs", type=int, default=3 if name != "listing" else 2)
        p.add_argument("--budget", type=float, default=200.0, help="stop launching once OUT/ledger.jsonl reaches it")
        p.add_argument("--reserve", type=float, default=2.0)
        p.add_argument("--tag")
        p.add_argument("--fill", action="store_true", help="only top each case up to --runs valid runs")
        p.add_argument("--stop-at", type=float, default=0.8,
                       help="stop launching once the five-hour usage window reaches this share (exit 3)")
        if name == "owner":
            p.add_argument("--arms", default="with,ablated,ablated-adr")
        if name == "run":
            p.add_argument("--skills")
            p.add_argument("--cases", help="comma-separated case names or globs; other cases of --skills do not run")
            p.add_argument("--arms", default="with,ablated")
            p.add_argument("--parallel", type=int, default=4, help="runs at once (each run is its own plugin eval)")
            p.add_argument("--cap", type=float, default=25.0, help="--max-cost-usd for one plugin eval")
    a = ap.parse_args()
    {"run": cmd_run, "owner": cmd_owner, "listing": cmd_listing, "table": cmd_table}[a.cmd](a)


if __name__ == "__main__":
    main()
