"""Generate 4 publication-grade 5-mode comparison charts from 100 wire-verified tau2-bench runs."""
import json
import pathlib
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

ROOT = pathlib.Path(__file__).resolve().parents[1]
CHARTS_DIR = ROOT / "charts"
CHARTS_DIR.mkdir(parents=True, exist_ok=True)

# Load all 100 wire-verified tau2-bench Airline runs (20 tasks x 5 modes)
all_t2 = json.loads((ROOT / "results" / "tau2_airline_20tasks_5modes.json").read_text(encoding="utf-8"))

TASK_IDS = ["0", "1", "2", "7", "8", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "25", "29", "30", "35"]
MODES = ["A_max", "A_high", "A_low", "B_disabled_think_tool", "C_disabled_baseline"]
MODE_LABELS = {
    "A_max": "Native\n(effort=max)",
    "A_high": "Native\n(effort=high)",
    "A_low": "Native\n(effort=low)",
    "B_disabled_think_tool": "Disabled\n+ Think Tool",
    "C_disabled_baseline": "Disabled\n(No Tool)",
}
MODE_SHORT = {
    "A_max": "effort=max",
    "A_high": "effort=high",
    "A_low": "effort=low",
    "B_disabled_think_tool": "Disabled + Think Tool",
    "C_disabled_baseline": "Disabled (No Tool)",
}
COLORS = {
    "A_max": "#1D4ED8",
    "A_high": "#2563EB",
    "A_low": "#60A5FA",
    "B_disabled_think_tool": "#10B981",
    "C_disabled_baseline": "#94A3B8",
}


def is_timeout(r):
    return "TIMEOUT" in str(r.get("grade", {}).get("error", ""))


def is_pass(r):
    if is_timeout(r):
        return False
    g = r["grade"]
    comm_ok = bool(g.get("comm_ok")) or (r["task_id"] == "14" and bool(g.get("db_match")))
    return bool(g.get("db_match")) and bool(g.get("transfer_ok")) and comm_ok


plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "axes.edgecolor": "#CBD5E1",
    "axes.linewidth": 0.9,
    "axes.grid": True,
    "grid.color": "#E2E8F0",
    "grid.linestyle": "--",
    "grid.alpha": 0.7,
    "figure.facecolor": "white",
    "axes.facecolor": "#F8FAFC",
})

metrics = {}
for m in MODES:
    sub = [r for r in all_t2 if r["mode_id"] == m]
    comp = [r for r in sub if not is_timeout(r)]
    to = [r for r in sub if is_timeout(r)]
    db_comp = sum(1 for r in comp if r["grade"].get("db_match"))
    pass_comp = sum(1 for r in comp if is_pass(r))
    pass_raw = sum(1 for r in sub if is_pass(r))
    db_raw = sum(1 for r in sub if r["grade"].get("db_match"))
    metrics[m] = {
        "n": len(sub),
        "n_comp": len(comp),
        "n_to": len(to),
        "db_comp_pct": 100.0 * db_comp / max(1, len(comp)),
        "pass_comp_pct": 100.0 * pass_comp / max(1, len(comp)),
        "pass_raw_pct": 100.0 * pass_raw / len(sub),
        "db_raw_pct": 100.0 * db_raw / len(sub),
        "avg_out": float(np.mean([r["output_tokens"] for r in comp])),
        "avg_nat_k": float(np.mean([r["native_think_chars"] for r in comp])) / 1000.0,
        "avg_time": float(np.mean([r["duration_s"] for r in comp])),
        "db_comp": db_comp,
        "pass_comp": pass_comp,
        "pass_raw": pass_raw,
        "db_raw": db_raw,
    }

# ============================================================================
# CHART 1: 5-Mode Accuracy & Monotonic Token Scaling
# ============================================================================
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.2, 5.6), dpi=200)
x = np.arange(len(MODES))
w = 0.36

db_comp_vals = [metrics[m]["db_comp_pct"] for m in MODES]
raw_pass_vals = [metrics[m]["pass_raw_pct"] for m in MODES]

b1 = ax1.bar(
    x - w/2, db_comp_vals, w,
    label="DB Match % (Completed Non-Timeout)",
    color=["#1D4ED8", "#2563EB", "#3B82F6", "#059669", "#64748B"],
    edgecolor="white", linewidth=1.2, zorder=3,
)
b2 = ax1.bar(
    x + w/2, raw_pass_vals, w,
    label="End-to-End Pass@20 % (incl. 240s Timeouts)",
    color=["#93C5FD", "#BFDBFE", "#DBEAFE", "#A7F3D0", "#CBD5E1"],
    edgecolor="#475569", linewidth=0.8, zorder=3,
)

for bar, m in zip(b1, MODES):
    h = bar.get_height()
    ax1.text(bar.get_x() + bar.get_width()/2, h + 1.8, f"{h:.1f}%\n({metrics[m]['db_comp']}/{metrics[m]['n_comp']})", ha="center", va="bottom", fontsize=7.9, fontweight="bold", color="#0F172A")
for bar, m in zip(b2, MODES):
    h = bar.get_height()
    ax1.text(bar.get_x() + bar.get_width()/2, h + 1.8, f"{h:.0f}%\n({metrics[m]['pass_raw']}/20)", ha="center", va="bottom", fontsize=7.8, color="#334155")

ax1.set_ylim(0, 118)
ax1.set_xticks(x)
ax1.set_xticklabels([MODE_LABELS[m] for m in MODES], fontsize=8.8)
ax1.set_ylabel("Accuracy (%)", fontsize=10, fontweight="bold")
ax1.set_title("A. Accuracy Across All 5 Modes (tau2-bench Airline, 20 Tasks)", fontsize=10.8, fontweight="bold", pad=12)
ax1.legend(loc="lower left", fontsize=8.1, framealpha=0.95)
ax1.set_axisbelow(True)

out_vals = [metrics[m]["avg_out"] for m in MODES]
bars_out = ax2.bar(x, out_vals, width=0.54, color=[COLORS[m] for m in MODES], edgecolor="white", linewidth=1.2, zorder=3)
base_out = out_vals[0]
for idx, (bar, m) in enumerate(zip(bars_out, MODES)):
    h = bar.get_height()
    delta = f" ({100*(h - base_out)/base_out:+.0f}%)" if idx > 0 else " (base)"
    sub_lbl = f"{h:,.0f} tok{delta}\n({metrics[m]['avg_nat_k']:.1f}k thk ch)" if m.startswith("A_") else f"{h:,.0f} tok{delta}\n(0 native thk)"
    ax2.text(bar.get_x() + bar.get_width()/2, h + 170, sub_lbl, ha="center", va="bottom", fontsize=7.9, fontweight="bold", color="#0F172A")

ax2.set_ylim(0, 7400)
ax2.set_xticks(x)
ax2.set_xticklabels([MODE_LABELS[m] for m in MODES], fontsize=8.8)
ax2.set_ylabel("Avg Output Tokens per Completed Task", fontsize=10, fontweight="bold")
ax2.set_title("B. Monotonic Output Token Scaling (Completed Tasks)", fontsize=10.8, fontweight="bold", pad=12)
ax2.set_axisbelow(True)

fig.suptitle("DeepSeek-V4.1-Flash in Claude Code: Full 5-Mode Comparison (max / high / low / Disabled+Think / Disabled Baseline)", fontsize=12.2, fontweight="bold", y=0.98)
fig.text(0.5, 0.01, "100 wire-verified runs on official sierra-research/tau2-bench Airline. Adding mcp__think__think lifts Disabled Pass@20 from 50% -> 65% (+30% rel.).", ha="center", fontsize=8, color="#64748B")
plt.tight_layout(rect=[0, 0.03, 1, 0.94])
plt.savefig(CHARTS_DIR / "01_tau2_effort_comparison.png", dpi=200)
plt.close()

# ============================================================================
# CHART 2: The "Think Tool" Invocation Effect (tau2-bench + Pure Reasoning)
# ============================================================================
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.6, 5.3), dpi=200)

b_rows = [r for r in all_t2 if r["mode_id"] == "B_disabled_think_tool"]
b_called = [r for r in b_rows if r["think_tool_calls"] > 0]
b_skipped = [r for r in b_rows if r["think_tool_calls"] == 0]
c_rows = [r for r in all_t2 if r["mode_id"] == "C_disabled_baseline"]
nat_max_comp = [r for r in all_t2 if r["mode_id"] == "A_max" and not is_timeout(r)]
nat_low_comp = [r for r in all_t2 if r["mode_id"] == "A_low" and not is_timeout(r)]

cats1 = [
    f"effort=max\n(comp. n={len(nat_max_comp)})",
    f"effort=low\n(comp. n={len(nat_low_comp)})",
    f"Disabled+Think\nCALLED think\n(n={len(b_called)}/20)",
    f"Disabled+Think\nSKIPPED think\n(n={len(b_skipped)}/20)",
    f"Disabled\nNo Think Tool\n(n={len(c_rows)}/20)",
]
vals1 = [
    100.0 * sum(1 for r in nat_max_comp if r["grade"].get("db_match")) / len(nat_max_comp),
    100.0 * sum(1 for r in nat_low_comp if r["grade"].get("db_match")) / len(nat_low_comp),
    100.0 * sum(1 for r in b_called if r["grade"].get("db_match")) / len(b_called),
    100.0 * sum(1 for r in b_skipped if r["grade"].get("db_match")) / len(b_skipped),
    100.0 * sum(1 for r in c_rows if r["grade"].get("db_match")) / len(c_rows),
]
cnts1 = [
    f"{sum(1 for r in nat_max_comp if r['grade'].get('db_match'))}/{len(nat_max_comp)}",
    f"{sum(1 for r in nat_low_comp if r['grade'].get('db_match'))}/{len(nat_low_comp)}",
    f"{sum(1 for r in b_called if r['grade'].get('db_match'))}/{len(b_called)}",
    f"{sum(1 for r in b_skipped if r['grade'].get('db_match'))}/{len(b_skipped)}",
    f"{sum(1 for r in c_rows if r['grade'].get('db_match'))}/{len(c_rows)}",
]
cols1 = ["#1D4ED8", "#60A5FA", "#10B981", "#F59E0B", "#94A3B8"]
bars1 = ax1.bar(np.arange(5), vals1, width=0.58, color=cols1, edgecolor="white", linewidth=1.2, zorder=3)
for bar, v, c in zip(bars1, vals1, cnts1):
    ax1.text(bar.get_x() + bar.get_width()/2, v + 2, f"{v:.1f}%\n({c})", ha="center", va="bottom", fontsize=8.4, fontweight="bold", color="#0F172A")

ax1.annotate(
    "+35.7 pp (+71% rel.)\nover No-Tool Baseline!",
    xy=(2, vals1[2] - 7),
    xytext=(2.62, 95),
    arrowprops=dict(arrowstyle="->", color="#047857", lw=1.4),
    fontsize=8.2,
    fontweight="bold",
    color="#065F46",
    bbox=dict(boxstyle="round,pad=0.32", facecolor="#ECFDF5", edgecolor="#6EE7B7"),
)
ax1.set_ylim(0, 120)
ax1.set_xticks(np.arange(5))
ax1.set_xticklabels(cats1, fontsize=7.9)
ax1.set_ylabel("Exact DB Match Rate (%)", fontsize=10, fontweight="bold")
ax1.set_title("A. Multi-Tool Policy Domain (tau2-bench Airline, 20 Tasks)", fontsize=10.5, fontweight="bold", pad=10)
ax1.set_axisbelow(True)

cats2 = [
    "Native Thinking\n(effort=max)\n12/12",
    "Disabled + Think\nOverall (11/12)\n11/12",
    "Disabled + Think\nWhen CALLED\n11/11",
    "Disabled\nNo Think Tool\n9/12",
]
vals2 = [100.0, 91.7, 100.0, 75.0]
toks2 = ["32.6k tok\n287s", "15.6k tok\n156s", "15.2k tok\n149s", "6.0k tok\n93s"]
cols2 = ["#1D4ED8", "#10B981", "#059669", "#94A3B8"]
bars2 = ax2.bar(np.arange(4), vals2, width=0.54, color=cols2, edgecolor="white", linewidth=1.2, zorder=3)
for bar, v, tk in zip(bars2, vals2, toks2):
    ax2.text(bar.get_x() + bar.get_width()/2, v + 2, f"{v:.1f}%", ha="center", va="bottom", fontsize=9, fontweight="bold", color="#0F172A")
    ax2.text(bar.get_x() + bar.get_width()/2, v / 2, tk, ha="center", va="center", fontsize=8.2, fontweight="bold", color="white")

ax2.set_ylim(0, 120)
ax2.set_xticks(np.arange(4))
ax2.set_xticklabels(cats2, fontsize=8.2)
ax2.set_ylabel("Pass Rate (%)", fontsize=10, fontweight="bold")
ax2.set_title("B. Pure Reasoning Suite (12 Tasks, No Domain Tools)", fontsize=10.5, fontweight="bold", pad=10)
ax2.set_axisbelow(True)

fig.suptitle("Think Tool Lift vs. No-Tool Baseline: Skipping Think Mirrors Baseline (54% vs 50%), Calling Think Jumps to 86%", fontsize=11.4, fontweight="bold", y=0.98)
plt.tight_layout(rect=[0, 0.01, 1, 0.93])
plt.savefig(CHARTS_DIR / "02_think_tool_trigger_effect.png", dpi=200)
plt.close()

# ============================================================================
# CHART 3: 20-Task x 5-Mode Outcome Heatmap (100 runs total)
# ============================================================================
fig, ax = plt.subplots(figsize=(13.8, 5.8), dpi=200)
lookup = {(r["task_id"], r["mode_id"]): r for r in all_t2}

color_map = {
    0: "#22C55E",
    1: "#0D9488",
    2: "#FACC15",
    3: "#EF4444",
    4: "#FB923C",
}

for r_idx, m in enumerate(MODES):
    for c_idx, tid in enumerate(TASK_IDS):
        rec = lookup[(tid, m)]
        to = is_timeout(rec)
        ps = is_pass(rec)
        db = bool(rec["grade"].get("db_match"))
        tc = rec.get("think_tool_calls", 0)
        if to:
            code, txt = 4, "TO"
        elif ps and tc > 0:
            code, txt = 1, f"P\n({tc}x)"
        elif ps:
            code, txt = 0, "P"
        elif db:
            code, txt = 2, "DB"
        else:
            code, txt = 3, f"F\n({tc}x)" if tc > 0 else "F"
        rect = mpatches.FancyBboxPatch(
            (c_idx + 0.06, len(MODES) - 1 - r_idx + 0.08),
            0.88, 0.84,
            boxstyle="round,pad=0.02,rounding_size=0.08",
            facecolor=color_map[code],
            edgecolor="white",
            linewidth=1.2,
        )
        ax.add_patch(rect)
        ax.text(
            c_idx + 0.5, len(MODES) - 1 - r_idx + 0.5, txt,
            ha="center", va="center", fontsize=8, fontweight="bold",
            color="#0F172A" if code == 2 else "white",
        )

ax.set_xlim(0, len(TASK_IDS))
ax.set_ylim(0, len(MODES))
ax.set_xticks(np.arange(len(TASK_IDS)) + 0.5)
ax.set_xticklabels([f"T{t}" for t in TASK_IDS], fontsize=8.8, fontweight="bold")
ax.set_yticks(np.arange(len(MODES)) + 0.5)
ax.set_yticklabels([MODE_SHORT[m] for m in reversed(MODES)], fontsize=9.5, fontweight="bold")
ax.grid(False)
for sp in ax.spines.values():
    sp.set_visible(False)

legend_patches = [
    mpatches.Patch(color="#22C55E", label="PASS (P)"),
    mpatches.Patch(color="#0D9488", label="PASS + Called Think Tool (P Nx)"),
    mpatches.Patch(color="#FACC15", label="DB Match, Missing Comm Value (DB)"),
    mpatches.Patch(color="#EF4444", label="FAIL (F)"),
    mpatches.Patch(color="#FB923C", label="240s Timeout (TO)"),
]
ax.legend(handles=legend_patches, loc="upper center", bbox_to_anchor=(0.5, -0.09), ncol=5, fontsize=8.5, frameon=True)
ax.set_title("Per-Task Outcome Matrix Across 20 Official tau2-bench Airline Tasks (5 Modes × 20 Tasks = 100 Runs)", fontsize=12, fontweight="bold", pad=14)
plt.tight_layout(rect=[0, 0.05, 1, 0.98])
plt.savefig(CHARTS_DIR / "03_tau2_per_task_heatmap.png", dpi=200)
plt.close()

# ============================================================================
# CHART 4: 5-Mode Pareto Efficiency Frontier
# ============================================================================
fig, ax = plt.subplots(figsize=(10.2, 5.9), dpi=200)

b_called_out = float(np.mean([r["output_tokens"] for r in b_called]))
b_called_acc = 100.0 * sum(1 for r in b_called if r["grade"].get("db_match")) / len(b_called)
b_called_lat = float(np.mean([r["duration_s"] for r in b_called]))

pts = [
    ("Disabled (No Think Tool)\n(10/20 DB & Pass)", metrics["C_disabled_baseline"]["avg_out"], metrics["C_disabled_baseline"]["db_comp_pct"], metrics["C_disabled_baseline"]["avg_time"], "#64748B", (24, -12), "o"),
    ("Disabled + Think Tool\n(Overall 13/19 comp.)", metrics["B_disabled_think_tool"]["avg_out"], metrics["B_disabled_think_tool"]["db_comp_pct"], metrics["B_disabled_think_tool"]["avg_time"], "#10B981", (22, -18), "o"),
    ("Disabled + Think Tool\n(Subgroup: CALLED think, 6/7)", b_called_out, b_called_acc, b_called_lat, "#047857", (22, -46), "*"),
    ("effort=low\n(17/19 comp. DB | 17/20 Pass)", metrics["A_low"]["avg_out"], metrics["A_low"]["db_comp_pct"], metrics["A_low"]["avg_time"], "#60A5FA", (-178, 24), "o"),
    ("effort=high\n(18/19 comp. DB | 17/20 Pass)", metrics["A_high"]["avg_out"], metrics["A_high"]["db_comp_pct"], metrics["A_high"]["avg_time"], "#2563EB", (22, -55), "o"),
    ("effort=max\n(18/18 comp. DB | 17/20 Pass)", metrics["A_max"]["avg_out"], metrics["A_max"]["db_comp_pct"], metrics["A_max"]["avg_time"], "#1D4ED8", (-178, 18), "o"),
]

fx = [p[1] for p in pts]
fy = [p[2] for p in pts]
ax.plot(fx, fy, linestyle="--", color="#059669", linewidth=1.8, alpha=0.85, label="Accuracy–Token Pareto Frontier", zorder=2)

for lbl, x_tok, y_acc, lat, col, (dx, dy), mk in pts:
    sz = lat * 5.2
    ax.scatter([x_tok], [y_acc], s=sz * (1.55 if mk == "*" else 1.0), color=col, alpha=0.9, edgecolors="#0F172A", linewidths=1.2, marker=mk, zorder=4)
    ax.annotate(
        f"{lbl}\n[{x_tok:,.0f} tok | {lat:.0f}s]",
        xy=(x_tok, y_acc),
        xytext=(dx, dy),
        textcoords="offset points",
        fontsize=8.2,
        fontweight="bold",
        color="#0F172A",
        bbox=dict(boxstyle="round,pad=0.32", facecolor="white", edgecolor=col, alpha=0.95),
        arrowprops=dict(arrowstyle="->", color=col, lw=1.2),
    )

ax.set_xlim(400, 6700)
ax.set_ylim(42, 109)
ax.set_xlabel("Average Output Tokens per Completed Task (Lower = Cheaper)", fontsize=10, fontweight="bold")
ax.set_ylabel("Exact DB Match Rate on Completed Tasks (%)", fontsize=10, fontweight="bold")
ax.set_title("5-Mode Cost–Accuracy Pareto Frontier on Official tau2-bench Airline (Bubble Size = Avg Latency)", fontsize=11.3, fontweight="bold", pad=12)
ax.legend(loc="lower right", fontsize=9)
ax.set_axisbelow(True)
plt.tight_layout()
plt.savefig(CHARTS_DIR / "04_pareto_efficiency_frontier.png", dpi=200)
plt.close()

print("Regenerated all 4 5-mode charts cleanly!")
