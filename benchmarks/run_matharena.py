"""
Official MathArena/apex_2025 benchmark runner ported to Claude Code.
DeepSeek-V4.1-Flash official release benchmark (12 frontier math olympiad problems).
Compares ONLY:
  A_max                 : Claude Code native --effort max (no think tool)
  B_disabled_think_tool : thinking={"type":"disabled"} + mcp__think__think tool
"""
import argparse
import concurrent.futures
import json
import pathlib
import re
import subprocess
import threading
import time

import sympy as sp

from streaming_proxy import StreamingEvalProxy, THINK_SERVER_JS, TWO_MODES, parse_claude_stream_json

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data" / "matharena" / "apex_2025.json"


def latex_to_sympy(expr: str):
    """Best-effort converter from LaTeX math answer to sympy expression."""
    s = expr.strip()
    s = re.sub(r"^\\\((.*)\\\)$", r"\1", s, flags=re.S).strip()
    s = re.sub(r"^\\\[(.*)\\\]$", r"\1", s, flags=re.S).strip()
    s = s.strip("$").strip()
    s = re.sub(r"^\\boxed\{(.*)\}$", r"\1", s, flags=re.S).strip()
    s = s.replace(r"\displaystyle", "").replace(r"\textstyle", "")
    s = s.replace(r"\left", "").replace(r"\right", "")
    s = s.replace(r"\,", "").replace(r"\!", "").replace(r"\;", "").replace(r"\:", "")
    s = s.replace("−", "-").replace("×", "*").replace(r"\cdot", "*").replace(r"\times", "*")
    s = s.replace(r"\pi", "pi")
    # Convert \frac{a}{b} (handles simple nested once)
    for _ in range(3):
        s = re.sub(r"\\d?frac\{([^{}]+)\}\{([^{}]+)\}", r"((\1)/(\2))", s)
        s = re.sub(r"\\sqrt\{([^{}]+)\}", r"sqrt(\1)", s)
    # Remove commas inside large integers like 6,266,942,768
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    # Insert implicit multiplication: 2 sqrt(3) -> 2*sqrt(3), 8 pi -> 8*pi, 2( -> 2*(
    s = re.sub(r"(\d)\s*(sqrt|pi|\()", r"\1*\2", s)
    s = re.sub(r"(\)|pi)\s*(\d|sqrt|pi|\()", r"\1*\2", s)
    s = s.replace("^", "**")
    return sp.sympify(s, locals={"pi": sp.pi, "sqrt": sp.sqrt, "e": sp.E})


def extract_answer(text: str) -> str:
    m = re.findall(r"<answer>(.*?)</answer>", text, flags=re.S | re.I)
    if m:
        return m[-1].strip()
    # Fallback: last \boxed{...}
    b = re.findall(r"\\boxed\{([^{}]+(?:\{[^{}]*\}[^{}]*)*)\}", text)
    if b:
        return b[-1].strip()
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def grade_math(pred_text: str, gold_raw: str) -> tuple[bool, str]:
    pred_raw = extract_answer(pred_text)
    if not pred_raw:
        return False, f"EMPTY (gold={gold_raw})"
    # Exact string shortcut
    if re.sub(r"\s+", "", pred_raw) == re.sub(r"\s+", "", gold_raw):
        return True, f"got={pred_raw} == gold={gold_raw}"
    try:
        g_expr = latex_to_sympy(gold_raw)
        p_expr = latex_to_sympy(pred_raw)
        diff = sp.simplify(p_expr - g_expr)
        ok = bool(diff == 0)
        if not ok:
            try:
                ok = abs(complex(p_expr.evalf()) - complex(g_expr.evalf())) < 1e-9
            except Exception:
                pass
        return ok, f"got={pred_raw} | gold={gold_raw}"
    except Exception as e:
        return False, f"PARSE_ERR({e}) got={pred_raw[:60]} | gold={gold_raw}"


def run_one(proxy: StreamingEvalProxy, item: dict, mode: dict, timeout_s: int) -> dict:
    pidx = item["problem_idx"]
    run_key = f"ma_{pidx}__{mode['id']}"
    base_url = proxy.register(run_key, mode["proxy_spec"])

    prompt = (
        "Solve the following competition mathematics problem rigorously by hand (no code execution tools are available).\n"
        "Show clear reasoning if helpful, and put ONLY your final simplified exact answer (integer, reduced fraction, or exact LaTeX expression) inside `<answer>...</answer>` tags.\n\n"
        f"Problem ({item.get('source', '')}):\n{item['problem']}"
    )

    mcp_cfg = (
        {"mcpServers": {"think": {"command": "node", "args": [THINK_SERVER_JS]}}}
        if mode["use_think_tool"]
        else {"mcpServers": {}}
    )
    settings = {"env": {"ANTHROPIC_BASE_URL": base_url}}
    cmd = [
        "claude", "-p", prompt,
        "--output-format", "stream-json",
        "--verbose",
        "--tools", "",
        "--strict-mcp-config",
        "--mcp-config", json.dumps(mcp_cfg),
        "--permission-mode", "bypassPermissions",
        "--no-session-persistence",
        "--settings", json.dumps(settings),
    ]
    if mode["effort"]:
        cmd += ["--effort", mode["effort"]]
    if mode["use_think_tool"]:
        cmd += ["--allowedTools", "mcp__think__think"]

    t0 = time.time()
    timed_out = False
    try:
        r = subprocess.run(
            cmd,
            cwd=str(ROOT),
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
        passed, detail = False, f"TIMEOUT({timeout_s}s)"
    elif parsed["api_err"]:
        passed, detail = False, f"API_ERR: {parsed['api_err']}"
    else:
        passed, detail = grade_math(parsed["combined_text"], item["answer"])

    return {
        "suite": "matharena_apex_2025",
        "problem_idx": pidx,
        "source": item.get("source"),
        "gold": item["answer"],
        "mode_id": mode["id"],
        "passed": passed,
        "detail": detail,
        "duration_s": round(dt, 2),
        "num_turns": parsed["num_turns"],
        "native_think_chars": parsed["native_think_chars"],
        "think_tool_calls": parsed["think_tool_calls"],
        "think_tool_chars": parsed["think_tool_chars"],
        "input_tokens": parsed["input_tokens"],
        "cache_read_tokens": parsed["cache_read_tokens"],
        "output_tokens": parsed["output_tokens"],
        "cost_usd": parsed["cost_usd"],
        "rc": rc,
        "final_text_tail": parsed["combined_text"][-400:],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--indices", default="1,2,3,5,6,8,10,11", help="Comma-separated problem_idx list (1..12) or 'all'")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--out", default=str(ROOT / "results" / "matharena_run.json"))
    args = ap.parse_args()

    items = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    if args.indices.lower() != "all":
        want = {int(x.strip()) for x in args.indices.split(",") if x.strip()}
        items = [x for x in items if x["problem_idx"] in want]

    proxy = StreamingEvalProxy()
    out_path = pathlib.Path(args.out)
    results = []
    lock = threading.Lock()
    jobs = [(it, m) for it in items for m in TWO_MODES]
    print(f"[MathArena/apex_2025] Running {len(jobs)} jobs ({len(items)} problems x 2 modes), workers={args.workers}", flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(run_one, proxy, it, m, args.timeout): (it["problem_idx"], m["id"]) for it, m in jobs}
        for f in concurrent.futures.as_completed(futs):
            rec = f.result()
            with lock:
                results.append(rec)
                out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
                st = "PASS" if rec["passed"] else "FAIL"
                print(
                    f"[{len(results):2d}/{len(jobs)}] P{rec['problem_idx']:02d} ({str(rec['source'])[:20]:20s}) | {rec['mode_id']:21s} "
                    f"| {st} | {rec['duration_s']:5.1f}s | nat={rec['native_think_chars']:6d} "
                    f"| tool={rec['think_tool_calls']}x/{rec['think_tool_chars']:5d}c | out={rec['output_tokens']:5d} | {rec['detail'][:48]}",
                    flush=True,
                )

    proxy.close()
    print("\n=== MATHARENA SUMMARY ===", flush=True)
    for m in TWO_MODES:
        sub = [r for r in results if r["mode_id"] == m["id"]]
        p = sum(1 for r in sub if r["passed"])
        tot_t = sum(r["duration_s"] for r in sub)
        tot_out = sum(r["output_tokens"] for r in sub)
        tot_nat = sum(r["native_think_chars"] for r in sub)
        tot_tc = sum(r["think_tool_calls"] for r in sub)
        print(
            f"{m['id']:22s}: PASS={p}/{len(sub)} ({100*p/max(1,len(sub)):.1f}%) | avg_t={tot_t/max(1,len(sub)):.1f}s "
            f"| tot_out={tot_out} | nat_ch={tot_nat} | tool_calls={tot_tc}/{len(sub)}",
            flush=True,
        )


if __name__ == "__main__":
    main()
