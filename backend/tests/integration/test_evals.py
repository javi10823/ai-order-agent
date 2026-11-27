"""The eval runner itself: fake mode passes the whole dataset; live mode refuses to run without a key."""
from __future__ import annotations

import json

import pytest

from app.config import Settings
from evaluations import run_evals


@pytest.fixture(autouse=True)
def _results_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(run_evals, "RESULTS", tmp_path / "results")


def test_dataset_is_well_formed():
    data = json.loads(run_evals.DATASET.read_text(encoding="utf-8"))
    cases = data["cases"]
    assert len(cases) >= 14 and len({c["id"] for c in cases}) == len(cases)
    required = {"id", "input", "expected_status", "expected_customer", "expected_items", "expected_warnings",
                "expected_outcome", "prohibited_side_effects", "model_script"}
    for c in cases:
        assert required <= set(c), c["id"]
        assert c["expected_outcome"] in run_evals.OUTCOMES


@pytest.mark.parametrize("engine", ["langgraph", "openai-agents"])
def test_fake_mode_passes_every_case(tmp_path, engine):
    assert run_evals.main(["--mode", "fake", "--engine", engine]) == 0
    out = next((tmp_path / "results").glob(f"*-fake-{engine}.json"))
    summary = json.loads(out.read_text())["summary"]
    assert summary["failed"] == 0 and summary["total"] >= 14


def test_a_wrong_expectation_is_reported_as_failure(tmp_path, monkeypatch):
    data = json.loads(run_evals.DATASET.read_text(encoding="utf-8"))
    data["cases"][0]["expected_total"] = "1.00"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(data))
    monkeypatch.setattr(run_evals, "DATASET", bad)
    assert run_evals.main(["--mode", "fake", "--case", data["cases"][0]["id"]]) == 1


def test_live_mode_without_key_exits_nonzero_and_runs_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(run_evals, "get_settings", lambda: Settings(_env_file=None, openai_api_key="", openai_model=""))
    assert run_evals.main(["--mode", "live"]) == 2
    assert "OPENAI_API_KEY" in capsys.readouterr().err
    assert not (tmp_path / "results").exists()


def test_unknown_case_id_exits_2():
    assert run_evals.main(["--mode", "fake", "--case", "nope"]) == 2
