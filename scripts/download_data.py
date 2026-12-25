"""Download official benchmark datasets (tau2-bench Airline & MathArena/apex_2025)."""
import json
import pathlib
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def download(url: str, dst: pathlib.Path) -> bytes:
    dst.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
    dst.write_bytes(raw)
    print(f"Saved {dst.relative_to(ROOT)} ({len(raw):,} bytes)")
    return raw


def main():
    # 1. MathArena/apex_2025 (12 official olympiad problems)
    ma_raw = download(
        "https://datasets-server.huggingface.co/rows?dataset=MathArena/apex_2025&config=default&split=train&offset=0&length=100",
        DATA / "matharena" / "apex_2025_raw.json",
    )
    ma_rows = [r["row"] for r in json.loads(ma_raw)["rows"]]
    (DATA / "matharena" / "apex_2025.json").write_text(
        json.dumps(ma_rows, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Extracted {len(ma_rows)} MathArena/apex_2025 problems.")

    # 2. sierra-research/tau2-bench Airline official data
    base = "https://raw.githubusercontent.com/sierra-research/tau2-bench/main/data/tau2/domains/airline"
    for fname in ("tasks.json", "policy.md", "db.json"):
        download(f"{base}/{fname}", DATA / "tau2_airline" / fname)


if __name__ == "__main__":
    main()
