import json

import pytest

from docextract.extract.gate import main

BASELINE = {
    "run": {
        "receipts": 10,
        "extractor": "x",
        "overall_f1": 0.8,
        "field_f1": {"company": 0.7, "date": 1.0, "address": 0.5, "total": 0.9},
        "tolerance": 0.02,
        "field_tolerance": 0.05,
    }
}


def metrics(overall: float, **fields: float) -> dict:
    per_field = {"company": 0.7, "date": 1.0, "address": 0.5, "total": 0.9} | fields
    return {
        "receipts": 10,
        "extractor": "x",
        "overall": {"f1": overall},
        "per_field": {name: {"f1": f1} for name, f1 in per_field.items()},
    }


@pytest.fixture
def files(tmp_path):
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps(BASELINE))

    def write(data: dict):
        path = tmp_path / "metrics.json"
        path.write_text(json.dumps(data))
        return ["run", str(path), "--baseline", str(baseline)]

    return write, baseline


def test_same_scores_pass(files, capsys):
    write, _ = files
    assert main(write(metrics(0.8))) == 0
    assert "No regression" in capsys.readouterr().out


def test_drop_within_tolerance_passes(files):
    write, _ = files
    assert main(write(metrics(0.785, address=0.46))) == 0


def test_overall_drop_beyond_tolerance_fails(files, capsys):
    write, _ = files
    assert main(write(metrics(0.77))) == 1
    assert "regression in: overall" in capsys.readouterr().err


def test_single_field_drop_fails_even_if_overall_holds(files, capsys):
    write, _ = files
    assert main(write(metrics(0.8, total=0.8))) == 1
    assert "regression in: total" in capsys.readouterr().err


def test_different_receipt_count_is_not_comparable(files):
    write, _ = files
    assert main(write(metrics(0.8) | {"receipts": 5})) == 2


def test_unknown_run_name(files):
    write, _ = files
    args = write(metrics(0.8))
    args[0] = "missing"
    assert main(args) == 2


def test_update_rewrites_scores_and_keeps_tolerances(files):
    write, baseline = files
    assert main([*write(metrics(0.9, company=0.85)), "--update"]) == 0
    stored = json.loads(baseline.read_text())["run"]
    assert stored["overall_f1"] == 0.9
    assert stored["field_f1"]["company"] == 0.85
    assert (stored["tolerance"], stored["field_tolerance"]) == (0.02, 0.05)


def test_writes_github_step_summary(files, tmp_path, monkeypatch):
    write, _ = files
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    main(write(metrics(0.8)))
    assert "Eval gate: `run`" in summary.read_text()
