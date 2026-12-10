"""Fetch GitHub repository traffic (views, clones, referrers, paths) and merge into CSVs."""
import csv
import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

REPO = os.environ.get("GITHUB_REPOSITORY", "iqichen/konten-dojo")
OUT_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "traffic"


def _get_token() -> str:
    tok = os.environ.get("TRAFFIC_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if tok.strip():
        return tok.strip()
    p = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        text=True,
        capture_output=True,
        check=False,
    )
    for line in p.stdout.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError("No GitHub token found in TRAFFIC_TOKEN/GITHUB_TOKEN or git credential")


def _api_get(path: str, token: str) -> dict:
    url = f"https://api.github.com/repos/{REPO}{path}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "konten-dojo-traffic-archiver",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _load_daily_csv(csv_path: Path) -> Dict[str, dict]:
    rows: Dict[str, dict] = {}
    if not csv_path.exists():
        return rows
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            d = row.get("date", "").strip()
            if d:
                rows[d] = row
    return rows


def main():
    token = _get_token()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    repo_info = _api_get("", token)
    views = _api_get("/traffic/views", token)
    clones = _api_get("/traffic/clones", token)
    referrers = _api_get("/traffic/popular/referrers", token)
    paths = _api_get("/traffic/popular/paths", token)

    daily_path = OUT_DIR / "traffic_daily.csv"
    daily = _load_daily_csv(daily_path)

    for v in views.get("views", []):
        d = v["timestamp"][:10]
        cur = daily.setdefault(d, {"date": d, "views": "0", "unique_visitors": "0", "clones": "0", "unique_cloners": "0"})
        cur["views"] = str(max(int(cur.get("views") or 0), int(v["count"])))
        cur["unique_visitors"] = str(max(int(cur.get("unique_visitors") or 0), int(v["uniques"])))

    for c in clones.get("clones", []):
        d = c["timestamp"][:10]
        cur = daily.setdefault(d, {"date": d, "views": "0", "unique_visitors": "0", "clones": "0", "unique_cloners": "0"})
        cur["clones"] = str(max(int(cur.get("clones") or 0), int(c["count"])))
        cur["unique_cloners"] = str(max(int(cur.get("unique_cloners") or 0), int(c["uniques"])))

    fieldnames = ["date", "views", "unique_visitors", "clones", "unique_cloners"]
    with daily_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for d in sorted(daily.keys()):
            w.writerow({k: daily[d].get(k, "0") for k in fieldnames})

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    ref_path = OUT_DIR / "traffic_referrers.csv"
    with ref_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["snapshot_date", "referrer", "views", "unique_visitors"])
        for r in referrers if isinstance(referrers, list) else []:
            w.writerow([today, r.get("referrer", ""), r.get("count", 0), r.get("uniques", 0)])

    paths_csv = OUT_DIR / "traffic_paths.csv"
    with paths_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["snapshot_date", "path", "title", "views", "unique_visitors"])
        for p_item in paths if isinstance(paths, list) else []:
            w.writerow([today, p_item.get("path", ""), p_item.get("title", ""), p_item.get("count", 0), p_item.get("uniques", 0)])

    summary = {
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "stars": repo_info.get("stargazers_count", 0),
        "forks": repo_info.get("forks_count", 0),
        "watchers": repo_info.get("subscribers_count", 0),
        "14d_views": views.get("count", 0),
        "14d_unique_visitors": views.get("uniques", 0),
        "14d_clones": clones.get("count", 0),
        "14d_unique_cloners": clones.get("uniques", 0),
        "days_archived": len(daily),
    }
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
