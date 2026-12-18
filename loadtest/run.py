"""Run the Locust scenario at increasing numbers of users and summarize the results.

    uv run --group loadtest python loadtest/run.py --label baseline
    uv run --group loadtest python loadtest/run.py --label tuned --users 1 4 8 16 --seconds 45

For each user count it runs Locust headless for `--seconds`, then writes one Markdown table
per endpoint to `loadtest/results/<label>.md` (raw CSVs go to `data/loadtest/`, git-ignored).
"""

import argparse
import csv
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
RAW_DIR = HERE.parent / "data" / "loadtest"
RESULTS_DIR = HERE / "results"
ENDPOINTS = ("POST /documents", "GET /documents", "GET /documents/{id}", "Aggregated")


def run_level(host: str, users: int, seconds: int, prefix: Path) -> None:
    subprocess.run(
        [
            "locust",
            "-f",
            str(HERE / "locustfile.py"),
            "--headless",
            "--host",
            host,
            "--users",
            str(users),
            "--spawn-rate",
            str(users),
            "--run-time",
            f"{seconds}s",
            "--csv",
            str(prefix),
            "--only-summary",
        ],
        check=True,
        capture_output=True,
    )


def read_stats(prefix: Path) -> dict[str, dict[str, str]]:
    with open(f"{prefix}_stats.csv", newline="") as handle:
        return {row["Name"]: row for row in csv.DictReader(handle)}


def table(endpoint: str, rows: list[tuple[int, dict[str, str] | None]]) -> list[str]:
    """One row per user count. None = no request to this endpoint finished during the run."""
    lines = [
        f"#### {endpoint}",
        "",
        "| users | requests | failures | req/s | p50 ms | p95 ms | p99 ms | max ms |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for users, row in rows:
        if row is None:
            lines.append(f"| {users} | 0 completed | | | | | | |")
            continue
        lines.append(
            f"| {users} | {row['Request Count']} | {row['Failure Count']} | "
            f"{float(row['Requests/s']):.2f} | {row['50%']} | {row['95%']} | {row['99%']} | "
            f"{float(row['Max Response Time']):.0f} |"
        )
    return lines + [""]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="http://localhost:8000")
    parser.add_argument("--label", required=True, help="name for this configuration")
    parser.add_argument("--users", type=int, nargs="+", default=[1, 4, 8, 16])
    parser.add_argument("--seconds", type=int, default=45)
    args = parser.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(exist_ok=True)
    results: list[tuple[int, dict[str, dict[str, str]]]] = []
    for users in args.users:
        print(f"{args.label}: {users} users for {args.seconds}s ...", flush=True)
        prefix = RAW_DIR / f"{args.label}-u{users}"
        run_level(args.host, users, args.seconds, prefix)
        results.append((users, read_stats(prefix)))

    lines = [f"### {args.label} ({args.seconds}s per level, host {args.host})", ""]
    for endpoint in ENDPOINTS:
        lines += table(endpoint, [(users, stats.get(endpoint)) for users, stats in results])
    output = RESULTS_DIR / f"{args.label}.md"
    output.write_text("\n".join(lines))
    print("\n".join(lines))
    print(f"Written to {output}")


if __name__ == "__main__":
    main()
