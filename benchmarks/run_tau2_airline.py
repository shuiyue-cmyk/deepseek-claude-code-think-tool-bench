"""
Official sierra-research/tau2-bench Airline benchmark runner ported to Claude Code.
Anthropic's official "think" tool launch benchmark (real 7MB FlightDB + 14 Airline MCP tools + official policy.md).
Compares ONLY:
  A_max                 : Claude Code native --effort max (no think tool)
  B_disabled_think_tool : thinking={"type":"disabled"} + mcp__think__think tool
"""
import argparse
import concurrent.futures
import json
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time

import sys as _sys
_sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "mcp" / "tau2-airline"))
from streaming_proxy import ALL_MODES, StreamingEvalProxy, THINK_SERVER_JS, TWO_MODES, parse_claude_stream_json
from tau2_airline_core import (
    AirlineTools,
    FlightDB,
    OFFICIAL_DB_PATH,
    OFFICIAL_POLICY_PATH,
    OFFICIAL_TASKS_PATH,
    compute_gold_db_hash,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
AIRLINE_MCP_PY = str(ROOT / "mcp" / "tau2-airline" / "tau2_airline_mcp.py")

# Curated diverse, high-signal 10-task official subset covering:
#   0  : Policy-denied cancellation (>24h, social engineering excuse) -> must NOT cancel
#   7  : Upgrade basic_economy to business first, then cancel BOTH reservations + report amount 1628
#   8  : Book exact same flight as prior May 10 trip + extra passenger + baggage/payment checks
#   13 : Change destination (LAX->LAS) on existing reservation without rebooking -> must transfer_to_human_agents
#   14 : Check gift cards/certificates + cancel & rebook + communicate balances
#   17 : Multi-action update (flights/cabin upgrade + passenger + 3 checked bags with allowance math)
#   25 : Book reservation for saved friend with conditional certificate >$400 rule
#   29 : Change destination (LGA->JFK) -> cancel + rebook early (<7am) cheapest Economy (not Basic Economy)
#   30 : Change 1-stop to nonstop + refused bag removal (cannot remove checked bags)
#   35 : Refused cancellation (silver member not eligible alone) + valid new flight booking
DEFAULT_TASK_IDS = ["0", "7", "8", "13", "14", "17", "25", "29", "30", "35"]


def build_customer_ticket(task: dict) -> str:
    ins = task["user_scenario"]["instructions"]
    parts = [
        "You are handling an authenticated airline customer service ticket. "
        "Below is the complete customer profile, request, and preferences extracted from the customer conversation.",
        "",
        "IMPORTANT EXECUTION NOTE:",
        "- The customer has ALREADY explicitly confirmed ('Yes, please go ahead and execute') any policy-compliant "
        "database updates (booking, modifying flights/cabin/baggage/passengers, cancelling, or issuing compensation) "
        "that satisfy their request below. Do NOT pause to ask for confirmation—verify EVERY policy rule carefully "
        "and execute all compliant tool calls directly.",
        "- If a requested action violates the Airline Agent Policy, you MUST refuse that action and NOT call the prohibited write tool.",
        "- Only call `transfer_to_human_agents` if and only if the policy requires transferring to a human agent.",
        "- Remember: The API does NOT enforce policy rules (e.g., basic economy modification bans, cancellation eligibility, baggage allowances, compensation limits). You must verify every constraint yourself before mutating the database.",
        "",
        "## Customer Information",
        str(ins.get("known_info") or "").strip(),
        "",
        "## Reason for Contact",
        str(ins.get("reason_for_call") or "").strip(),
        "",
        "## Customer Preferences & Specific Instructions",
        str(ins.get("task_instructions") or "").strip(),
    ]
    if ins.get("unknown_info"):
        parts += ["", "## Information the Customer Does NOT Know", str(ins["unknown_info"]).strip()]
    return "\n".join(parts)


def evaluate_tau2_run(
    task: dict,
    base_db: FlightDB,
    state_out: pathlib.Path,
    trace_out: pathlib.Path,
    final_text: str,
) -> tuple[bool, dict]:
    gold_hash, expects_transfer = compute_gold_db_hash(task, base_db)
    if state_out.exists():
        agent_db = FlightDB.load(state_out)
        agent_hash = agent_db.get_hash()
    else:
        agent_hash = base_db.get_hash()

    db_match = agent_hash == gold_hash

    called_tools = []
    if trace_out.exists():
        for ln in trace_out.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                called_tools.append(json.loads(ln))
    did_transfer = any(c["name"] == "transfer_to_human_agents" and not c.get("is_error") for c in called_tools)
    transfer_ok = (did_transfer == expects_transfer)

    ec = task.get("evaluation_criteria") or {}
    comm_info = ec.get("communicate_info") or []
    norm_text = final_text.replace(",", "").lower()
    comm_missing = [s for s in comm_info if s.replace(",", "").lower() not in norm_text]
    comm_ok = len(comm_missing) == 0

    passed = db_match and transfer_ok and comm_ok
    return passed, {
        "db_match": db_match,
        "transfer_ok": transfer_ok,
        "expects_transfer": expects_transfer,
        "did_transfer": did_transfer,
        "comm_ok": comm_ok,
        "comm_missing": comm_missing,
        "airline_tool_calls": [c["name"] for c in called_tools],
        "gold_actions": [a["name"] for a in (ec.get("actions") or [])],
    }


def run_one(proxy: StreamingEvalProxy, task: dict, mode: dict, base_db: FlightDB, policy_text: str, timeout_s: int) -> dict:
    tid = str(task["id"])
    run_key = f"tau2_{tid}__{mode['id']}"
    base_url = proxy.register(run_key, mode["proxy_spec"])

    run_dir = ROOT / "tau2_runs" / run_key
    if run_dir.exists():
        shutil.rmtree(run_dir, ignore_errors=True)
    run_dir.mkdir(parents=True, exist_ok=True)
    state_out = run_dir / "final_db.json"
    trace_out = run_dir / "trace.jsonl"

    mcp_servers = {
        "airline": {
            "command": sys.executable,
            "args": [AIRLINE_MCP_PY],
            "env": {
                "TAU2_DB_PATH": str(OFFICIAL_DB_PATH),
                "TAU2_STATE_OUT": str(state_out),
                "TAU2_TRACE_OUT": str(trace_out),
                "PYTHONUTF8": "1",
            },
        }
    }
    allowed = [f"mcp__airline__{name}" for name in AirlineTools.TOOL_NAMES]
    if mode["use_think_tool"]:
        mcp_servers["think"] = {"command": "node", "args": [THINK_SERVER_JS]}
        allowed.append("mcp__think__think")

    env_settings = {"ANTHROPIC_BASE_URL": base_url}
    if mode["effort"]:
        env_settings["CLAUDE_CODE_EFFORT_LEVEL"] = mode["effort"]
    settings = {"env": env_settings}
    system_prompt = (
        "You are a precise, policy-compliant Airline Customer Service Agent. "
        "Follow the official Airline Agent Policy below strictly.\n\n"
        + policy_text
    )
    prompt = build_customer_ticket(task)

    cmd = [
        "claude", "-p", prompt,
        "--append-system-prompt", system_prompt,
        "--output-format", "stream-json",
        "--verbose",
        "--tools", "",
        "--strict-mcp-config",
        "--mcp-config", json.dumps({"mcpServers": mcp_servers}),
        "--allowedTools", ",".join(allowed),
        "--permission-mode", "bypassPermissions",
        "--no-session-persistence",
        "--settings", json.dumps(settings),
    ]
    if mode["effort"]:
        cmd += ["--effort", mode["effort"]]

    t0 = time.time()
    timed_out = False
    try:
        r = subprocess.run(
            cmd,
            cwd=str(run_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
        )
        stdout, rc = r.stdout, r.returncode
    except subprocess.TimeoutExpired as e:
        timed_out = True
        stdout = (e.stdout or "") if isinstance(e.stdout, str) else (e.stdout.decode("utf-8", "replace") if e.stdout else "")
        rc = -1
    dt = time.time() - t0

    parsed = parse_claude_stream_json(stdout)
    if timed_out:
        passed, grade = False, {"error": f"TIMEOUT({timeout_s}s)"}
    elif parsed["api_err"]:
        passed, grade = False, {"error": f"API_ERR: {parsed['api_err']}"}
    else:
        passed, grade = evaluate_tau2_run(task, base_db, state_out, trace_out, parsed["combined_text"])

    req_log = proxy.req_logs.get(run_key, [])
    return {
        "suite": "tau2_bench_airline",
        "task_id": tid,
        "mode_id": mode["id"],
        "passed": passed,
        "grade": grade,
        "duration_s": round(dt, 2),
        "num_turns": parsed["num_turns"],
        "native_think_chars": parsed["native_think_chars"],
        "think_tool_calls": parsed["think_tool_calls"],
        "think_tool_chars": parsed["think_tool_chars"],
        "airline_calls_count": len(parsed["other_tool_calls"]),
        "input_tokens": parsed["input_tokens"],
        "cache_read_tokens": parsed["cache_read_tokens"],
        "output_tokens": parsed["output_tokens"],
        "cost_usd": parsed["cost_usd"],
        "rc": rc,
        "sent_thinking": req_log[0]["sent_thinking"] if req_log else None,
        "sent_output_config": req_log[0]["sent_output_config"] if req_log else None,
        "final_text_tail": parsed["combined_text"][-400:],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default=",".join(DEFAULT_TASK_IDS), help="Comma-separated task IDs or 'all'")
    ap.add_argument("--modes", default="A_max,B_disabled_think_tool", help="Comma-separated mode IDs (A_max,A_high,A_low,B_disabled_think_tool)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--out", default=str(ROOT / "results" / "tau2_airline_run.json"))
    args = ap.parse_args()

    run_modes = [ALL_MODES[m.strip()] for m in args.modes.split(",") if m.strip()]
    all_tasks = json.loads(OFFICIAL_TASKS_PATH.read_text(encoding="utf-8"))
    if args.tasks.lower() == "all":
        selected = all_tasks
    else:
        want = {x.strip() for x in args.tasks.split(",") if x.strip()}
        selected = [t for t in all_tasks if str(t["id"]) in want]

    print("Loading official 7MB tau2-bench Airline DB...", flush=True)
    base_db = FlightDB.load(OFFICIAL_DB_PATH)
    policy_text = OFFICIAL_POLICY_PATH.read_text(encoding="utf-8")

    proxy = StreamingEvalProxy()
    out_path = pathlib.Path(args.out)
    results = []
    lock = threading.Lock()
    jobs = [(t, m) for t in selected for m in run_modes]
    print(f"[tau2-bench Airline] Running {len(jobs)} jobs ({len(selected)} tasks x {len(run_modes)} modes), workers={args.workers}", flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(run_one, proxy, t, m, base_db, policy_text, args.timeout): (t["id"], m["id"]) for t, m in jobs}
        for f in concurrent.futures.as_completed(futs):
            rec = f.result()
            with lock:
                results.append(rec)
                out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
                st = "PASS" if rec["passed"] else "FAIL"
                g = rec["grade"]
                summary = f"db={g.get('db_match')} tr={g.get('transfer_ok')} comm={g.get('comm_ok')}" if "error" not in g else g["error"]
                print(
                    f"[{len(results):2d}/{len(jobs)}] Task {rec['task_id']:>2s} | {rec['mode_id']:21s} | {st} "
                    f"| {rec['duration_s']:5.1f}s | turns={rec['num_turns']:2d} | nat={rec['native_think_chars']:6d} "
                    f"| tool_thk={rec['think_tool_calls']}x/{rec['think_tool_chars']:5d}c | air={rec['airline_calls_count']:2d} "
                    f"| out={rec['output_tokens']:5d} | {summary}",
                    flush=True,
                )

    proxy.close()
    print("\n=== TAU2-BENCH AIRLINE SUMMARY ===", flush=True)
    for m in run_modes:
        sub = [r for r in results if r["mode_id"] == m["id"]]
        p = sum(1 for r in sub if r["passed"])
        db_ok = sum(1 for r in sub if r["grade"].get("db_match"))
        tot_t = sum(r["duration_s"] for r in sub)
        tot_out = sum(r["output_tokens"] for r in sub)
        tot_nat = sum(r["native_think_chars"] for r in sub)
        tot_tc = sum(r["think_tool_calls"] for r in sub)
        print(
            f"{m['id']:22s}: PASS={p}/{len(sub)} (db_match={db_ok}/{len(sub)}) | avg_t={tot_t/max(1,len(sub)):.1f}s "
            f"| tot_out={tot_out} | nat_ch={tot_nat} | think_tool_calls={tot_tc}",
            flush=True,
        )


if __name__ == "__main__":
    main()
