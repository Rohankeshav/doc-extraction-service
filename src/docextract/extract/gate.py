"""The eval-regression gate: fail CI when a change makes extraction worse.

`evals/baseline.json` stores the accepted dev-split F1 per field for each eval run CI
does (e.g. "keyword-dev-dataset"). After `docextract-extract-eval` writes a fresh metrics
file, this command compares the two:

- overall F1 may not drop by more than `tolerance` (absolute, e.g. 0.01 = 1 point)
- no single field's F1 may drop by more than `field_tolerance`

The keyword extractor is deterministic, so its tolerance is 0. Claude's sampling varies a
little between runs (M3), so its tolerances are a few points, wider for fields with fewer
examples to average over.

When a change *improves* the scores, re-run with `--update` and commit the new baseline,
so the next change has to beat it.

Usage:
    uv run docextract-eval-gate keyword-dev-dataset data/extract/keyword-dev-dataset-metrics.json
    uv run docextract-eval-gate claude-dev-dataset data/extract/dev-dataset-metrics.json --update
"""

import argparse
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from docextract.schema import FIELD_NAMES

DEFAULT_BASELINE = Path("evals/baseline.json")


@dataclass
class Check:
    name: str
    baseline: float
    current: float
    tolerance: float

    @property
    def delta(self) -> float:
        return self.current - self.baseline

    @property
    def passed(self) -> bool:
        # A small epsilon so float noise in rounded F1 values can't fail a zero-tolerance gate.
        return self.delta >= -self.tolerance - 1e-9


def compare(metrics: dict, baseline: dict) -> list[Check]:
    checks = [
        Check("overall", baseline["overall_f1"], metrics["overall"]["f1"], baseline["tolerance"])
    ]
    for field in FIELD_NAMES:
        checks.append(
            Check(
                field,
                baseline["field_f1"][field],
                metrics["per_field"][field]["f1"],
                baseline["field_tolerance"],
            )
        )
    return checks


def report(run: str, checks: list[Check], receipts: int) -> str:
    """A Markdown table, printed to the log and to the GitHub Actions job summary."""
    lines = [
        f"### Eval gate: `{run}` ({receipts} receipts)",
        "",
        "| | baseline F1 | this run | change | allowed drop | |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for check in checks:
        lines.append(
            f"| {check.name} | {check.baseline:.1%} | {check.current:.1%} | "
            f"{check.delta * 100:+.1f} pt | {check.tolerance * 100:.1f} pt | "
            f"{'✅' if check.passed else '❌'} |"
        )
    return "\n".join(lines)


def updated_entry(metrics: dict, previous: dict | None) -> dict:
    previous = previous or {"tolerance": 0.0, "field_tolerance": 0.0}
    return {
        "receipts": metrics["receipts"],
        "extractor": metrics["extractor"],
        "overall_f1": metrics["overall"]["f1"],
        "field_f1": {field: metrics["per_field"][field]["f1"] for field in FIELD_NAMES},
        "tolerance": previous["tolerance"],
        "field_tolerance": previous["field_tolerance"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail if extraction F1 dropped vs the baseline.")
    parser.add_argument("run", help="baseline entry name, e.g. keyword-dev-dataset")
    parser.add_argument("metrics", type=Path, help="metrics JSON from docextract-extract-eval")
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--update", action="store_true", help="accept these scores as baseline")
    args = parser.parse_args(argv)

    metrics = json.loads(args.metrics.read_text())
    baselines = json.loads(args.baseline.read_text()) if args.baseline.exists() else {}

    if args.update:
        baselines[args.run] = updated_entry(metrics, baselines.get(args.run))
        args.baseline.write_text(json.dumps(baselines, indent=2) + "\n")
        print(f"Baseline {args.run!r} updated in {args.baseline}.")
        return 0

    if args.run not in baselines:
        print(f"No baseline named {args.run!r} in {args.baseline}.", file=sys.stderr)
        return 2
    baseline = baselines[args.run]
    if metrics["receipts"] != baseline["receipts"]:
        print(
            f"Metrics cover {metrics['receipts']} receipts but the baseline covers "
            f"{baseline['receipts']}; the runs are not comparable.",
            file=sys.stderr,
        )
        return 2

    checks = compare(metrics, baseline)
    table = report(args.run, checks, metrics["receipts"])
    print(table)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(table + "\n\n")

    failed = [check.name for check in checks if not check.passed]
    if failed:
        print(f"\nEval regression in: {', '.join(failed)}.", file=sys.stderr)
        return 1
    print("\nNo regression.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
