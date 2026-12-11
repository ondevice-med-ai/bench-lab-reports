"""Release ledger validation and coherent warm latency reporting."""

import argparse
import hashlib
import json

import pytest
from test_report import _fake_run, _official

from omai import report


def _ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "REPO_ROOT", tmp_path)
    monkeypatch.setattr("shutil.which", lambda _: None)
    plans = {"one": ["A", "missing"], "two": ["B"], "empty": ["C"]}
    freezes = []
    runs = []
    for tag, ids in plans.items():
        raw = (json.dumps({"configurations": [{"id": i} for i in ids]}, indent=2) + "\n").encode()
        (tmp_path / f"{tag}.json").write_bytes(raw)
        freezes.append({"tag": tag, "commit": f"commit-{tag}", "plan": f"{tag}.json", "kind": "test"})
        if tag != "empty":
            run = _official(tmp_path, ids[0], f"commit-{tag}", plan=tuple(ids))
            run["run"]["freeze"].update(freeze_tags=[tag], official_plan={
                "path": f"{tag}.json", "sha256": hashlib.sha256(raw).hexdigest(), "config_ids": ids})
            runs.append(run)
    release = {"id": "release", "scope": "Synthetic scope.", "freezes": freezes,
               "not_included": [{"freeze": "one", "config_id": "missing", "run_id": None, "reason": "not started"},
                                {"freeze": "empty", "config_id": "C", "run_id": None, "reason": "not started"}]}
    path = tmp_path / "release.json"
    path.write_text(json.dumps(release), encoding="utf-8")
    return runs, release, path


def _save(path, release):
    path.write_text(json.dumps(release), encoding="utf-8")


def test_release_accepts_multiple_freezes_and_empty_freeze(tmp_path, monkeypatch):
    runs, release, path = _ledger(tmp_path, monkeypatch)
    result = report._check_release(runs, path)
    assert [f["plan_sha256_match"] for f in result["freezes"]] == ["exact", "exact", None]
    assert all(f["tag_verified"] is None for f in result["freezes"])


def test_release_accepts_crlf_plan_digest(tmp_path, monkeypatch):
    runs, _, path = _ledger(tmp_path, monkeypatch)
    raw = (tmp_path / "one.json").read_bytes()
    runs[0]["run"]["freeze"]["official_plan"]["sha256"] = hashlib.sha256(
        raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")).hexdigest()
    assert report._check_release(runs, path)["freezes"][0]["plan_sha256_match"] == "crlf"


def test_release_rejects_uncovered_plan(tmp_path, monkeypatch):
    runs, release, path = _ledger(tmp_path, monkeypatch)
    release["not_included"].pop(0)
    _save(path, release)
    with pytest.raises(SystemExit, match="not covered"):
        report._check_release(runs, path)


def test_release_rejects_undeclared_reservation(tmp_path, monkeypatch):
    runs, _, path = _ledger(tmp_path, monkeypatch)
    _official(tmp_path, "extra", "commit-one")
    with pytest.raises(SystemExit, match="undeclared"):
        report._check_release(runs, path)


def test_release_rejects_unlisted_freeze_and_duplicate(tmp_path, monkeypatch):
    runs, _, path = _ledger(tmp_path, monkeypatch)
    runs[0]["run"]["freeze"]["commit"] = "unknown"
    with pytest.raises(SystemExit, match="unlisted freeze"):
        report._check_release(runs, path)
    runs[0]["run"]["freeze"]["commit"] = "commit-one"
    with pytest.raises(SystemExit, match="duplicate"):
        report._check_release([runs[0], runs[0]], path)


def test_release_requires_publication(tmp_path):
    parser = argparse.ArgumentParser()
    report.register(parser.add_subparsers(dest="command", required=True))
    args = parser.parse_args(["report", "run", "--out", str(tmp_path / "out"), "--title", "title",
                              "--release", str(tmp_path / "release.json")])
    with pytest.raises(SystemExit, match="requires --publication"):
        args.func(args)


@pytest.mark.parametrize("field,value", [("path", "wrong.json"), ("config_ids", ["A"]), ("sha256", "wrong")])
def test_release_rejects_modified_recorded_plan(tmp_path, monkeypatch, field, value):
    runs, _, path = _ledger(tmp_path, monkeypatch)
    runs[0]["run"]["freeze"]["official_plan"][field] = value
    with pytest.raises(SystemExit, match="plan"):
        report._check_release(runs, path)


def test_release_disclosure_and_manifest(tmp_path, monkeypatch):
    runs, _, path = _ledger(tmp_path, monkeypatch)
    fake = _fake_run(tmp_path, "fixture", {"png": True})
    loaded = report.load_run(fake, allow_legacy=True)
    loaded.update(scores_verified=True, input_doc_result={"verified": True})
    monkeypatch.setattr(report, "load_run", lambda *a, **k: loaded)
    info = report._check_release(runs, path)
    monkeypatch.setattr(report, "_check_release", lambda *a: info)
    monkeypatch.setattr(report, "_git", lambda *a: None)
    report.build_report([fake], tmp_path / "out", "title", "caveat", publication=True, release=path)
    md = (tmp_path / "out/report.md").read_text(encoding="utf-8")
    assert "## Scope" in md and "## Not included" in md and "`missing` - one - no run - not started" in md
    manifest = json.loads((tmp_path / "out/manifest.json").read_text(encoding="utf-8"))
    assert manifest["release"]["freezes"][2]["plan_sha256_match"] is None


def test_coherent_warm_latency(tmp_path):
    run = _fake_run(tmp_path, "fixture", {"png": True})
    loaded = report.load_run(run, allow_legacy=True)
    first, warm = loaded["preds"]
    first["timing"].update(first_request_after_load=True, end_to_end_s=100)
    warm["timing"].update(first_request_after_load=False, end_to_end_s=12.34)
    anomalous = {**warm, "doc_id": "anomaly", "timing": {**warm["timing"], "end_to_end_s": 500}}
    loaded["preds"].append(anomalous)
    loaded["docs"].append({**loaded["docs"][0], "doc_id": "anomaly", "content_kind": "anomalous"})
    assert report.headline_rows("fixture", loaded)[0]["median_s_per_coherent_report"] == 12.3


def test_grouped_figure_metadata_and_render(tmp_path):
    llama = {"run": {"run_config": {"id": "A-x"}, "freeze": {"commit": "c1"},
                     "model_config": {"family": "Model X-it", "quantization": "Q4 (weights)"}}}
    strata = {"run": {"run_config": {"id": "B-textlayer-x"}, "freeze": {"commit": "c2"}, "runtime_engine": "strata",
                      "model_config": {"family": "Model X-it", "quantization": "Q4 (weights)"}}}
    rules = {"run": {"run_config": {"id": "C-ocr-rules"}, "freeze": {"commit": "c1"}}}
    kinds = {"c1": "blind holdout", "c2": "retrospective"}
    meta = {"a": report.run_meta(llama, kinds), "b": report.run_meta(strata, kinds), "c": report.run_meta(rules, kinds)}
    assert meta["a"] == {"model": "Model X (Q4)", "runtime": "llama.cpp", "mode": "page image → vision model",
                         "kind": "blind holdout"}
    assert meta["b"]["runtime"] == "Strata" and meta["b"]["mode"] == "PDF text → model"
    assert meta["c"]["model"] == "OCR + rules, no model" and meta["c"]["mode"] == "OCR text → rules"
    rows = [{"configuration": lab, "rendition": rend, "correct_pct": 90.0, "correct_pct_ci": "90.0 [80.0-95.0]",
             "median_s_per_coherent_report": sec} for lab, rend, sec in
            (("a", "png", 10.0), ("b", "pdf", None), ("c", "scan", 4.0))]
    report.figure_grouped(rows, meta, tmp_path / "f.png", "t")
    assert (tmp_path / "f.png").stat().st_size > 0
