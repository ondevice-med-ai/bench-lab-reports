"""Row-level analysis of EXP-001 D runs: silent errors, review burden, recoveries/regressions, cost.

Scoring itself is the frozen scorer (``omai.scoring.score.score_document``); this module only adds the views
D needs. A predicted row is *silent* when it is wrong (matched but not ``record_correct``) or fabricated and the
pipeline did not mark it ``needs_review``. Omitted ground-truth rows are silent by definition (nothing is shown).
Runs without a D trace (C-geo has one; LLM-only reference arms have none) mark nothing for review.

Usage (LabSynth):
  python experiments/EXP-001/d_analysis.py --dataset datasets/labsynth/v1-fresh --baseline C-geo \
      --run C-geo=<run dir> --run D-ondemand=<run dir> --run D-always=<run dir> --run B-textlayer=<run dir> \
      --out <new dir>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import statistics as st
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from omai.fetch import sha256  # noqa: E402
from omai.scoring.cli import load_schema, schema_errors  # noqa: E402
from omai.scoring.score import _coerce_results, align, score_document  # noqa: E402

_SCHEMA = load_schema("extraction-1")

BOOT_B, BOOT_SEED = 2000, 20261212


def load_outcomes(run_dir: Path, job: str, n_rows: int) -> list[bool]:
    """``needs_review`` per output row, in output order (all False when the run has no D trace)."""
    f = run_dir / "d_trace" / f"{job}.json"
    meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    if meta.get("pipeline") != "D-hybrid":
        return [False] * n_rows            # reference arms without review capability mark nothing
    if not f.exists():
        raise SystemExit(f"{run_dir.name}/{job}: D run without its D trace")
    pred = json.loads((run_dir / "predictions" / f"{job}.json").read_text(encoding="utf-8"))
    if pred.get("d_trace_sha256") != sha256(f):           # mandatory: the trace is bound to its prediction
        raise SystemExit(f"{run_dir.name}/{job}: D trace missing its digest or not matching the prediction")
    if (meta.get("d_trace_sha256") or {}).get(f.name) != pred["d_trace_sha256"]:
        raise SystemExit(f"{run_dir.name}/{job}: D trace digest differs from the one recorded in run.json")
    trace = json.loads(f.read_text(encoding="utf-8"))
    outs = [o for o in trace.get("outcomes", []) if o.get("in_output", o.get("status") != "dropped")]
    flags = [bool(o.get("needs_review", o.get("status") in ("conflict", "unresolved"))) for o in outs]
    if len(flags) != n_rows:
        raise SystemExit(f"{run_dir.name}/{job}: {len(flags)} outcomes for {n_rows} output rows")
    return flags


def analyse_document(gt: dict, pred: dict | None, review: list[bool] | None) -> dict:
    """One document. ``pred`` is the runner prediction (status, output) or None if missing."""
    ok = bool(pred) and pred.get("status") == "ok" and isinstance(pred.get("output"), dict) \
        and not schema_errors(pred["output"], _SCHEMA)
    output = pred["output"] if ok else None
    res = score_document(gt, output, schema_valid=ok, status=(pred or {}).get("status", "missing"))
    gt_rows = gt["results"]
    preds = _coerce_results(output)
    review = review if (ok and review is not None) else [False] * len(preds)
    matches, miss_g, extra_p = align(gt_rows, preds)
    correct_by_gt = {r["row_id"]: bool(r["record_correct"]) for r in res["records"] if r["kind"] == "matched"}
    row_state: dict[str, bool] = {g["row_id"]: False for g in gt_rows}
    d = {"n_gt": len(gt_rows), "n_pred": len(preds), "correct": 0, "wrong_silent": 0, "wrong_review": 0,
         "correct_review": 0, "fabricated_silent": 0, "fabricated_review": 0, "omitted": len(miss_g),
         "review_rows": sum(review), "critical": res["summary"]["critical"], "status": res["summary"]["status"]}
    for m in matches:
        gid = gt_rows[m.gt_index]["row_id"]
        good = correct_by_gt.get(gid, False)
        row_state[gid] = good
        flagged = review[m.pred_index]
        if good:
            d["correct"] += 1
            d["correct_review"] += flagged
        else:
            d["wrong_review" if flagged else "wrong_silent"] += 1
    for pi in extra_p:
        d["fabricated_review" if review[pi] else "fabricated_silent"] += 1
    d["silent_errors"] = d["wrong_silent"] + d["fabricated_silent"] + d["omitted"]
    d["row_state"] = row_state
    return d


def _boot(docs: list[dict], num: str, den: str) -> list[float] | None:
    by: dict[str, list[dict]] = {}
    for x in docs:
        by.setdefault(x["content_id"], []).append(x)
    ids = sorted(by)
    if len(ids) < 2:
        return None
    rng = random.Random(BOOT_SEED)
    vals = []
    for _ in range(BOOT_B):
        s = [x for c in (rng.choice(ids) for _ in ids) for x in by[c]]
        dd = sum(x[den] for x in s)
        if dd:
            vals.append(sum(x[num] for x in s) / dd)
    if not vals:
        return None
    vals.sort()
    return [vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]]


def summarise(docs: list[dict]) -> dict:
    tot = {k: sum(x[k] for x in docs) for k in ("n_gt", "correct", "wrong_silent", "wrong_review", "correct_review",
                                                "fabricated_silent", "fabricated_review", "omitted", "review_rows",
                                                "silent_errors")}
    crit: dict[str, int] = {}
    for x in docs:
        for k, v in x["critical"].items():
            crit[k] = crit.get(k, 0) + v
    n = tot["n_gt"] or 1
    return {**tot, "n_docs": len(docs), "n_failed": sum(x["status"] != "ok" for x in docs),
            "record_correct_pct": 100 * tot["correct"] / n, "record_correct_ci95": _boot(docs, "correct", "n_gt"),
            "silent_per_100": 100 * tot["silent_errors"] / n, "silent_ci95": _boot(docs, "silent_errors", "n_gt"),
            "review_rows_per_report": tot["review_rows"] / max(len(docs), 1),
            "review_precision": (tot["wrong_review"] + tot["fabricated_review"]) / tot["review_rows"]
            if tot["review_rows"] else None,
            "critical_total": sum(crit.values()), "critical": crit}


def costs(run_dir: Path, jobs: list[str]) -> dict:
    preds = [json.loads((run_dir / "predictions" / f"{j}.json").read_text(encoding="utf-8")) for j in jobs
             if (run_dir / "predictions" / f"{j}.json").exists()]
    t = [p.get("timing") or {} for p in preds if p.get("status") == "ok"]
    e2e = [x["end_to_end_s"] for x in t if x.get("end_to_end_s") is not None]
    nreq = [x.get("n_requests") for x in t if x.get("n_requests") is not None]
    comp = []
    for p in preds:
        if "completion_tokens" in (p.get("timing") or {}):
            comp.append(p["timing"]["completion_tokens"] or 0)
        elif p.get("pages"):
            comp.append(sum(((pg.get("usage") or {}).get("completion_tokens") or 0) for pg in p["pages"]))
    meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    m = meta.get("measurements") or {}
    return {"refiner_failed": sum(1 for p in preds if p.get("d_refiner_failed")),
            "jobs_not_ok": sum(1 for p in preds if p.get("status") != "ok"),
            "median_s_per_report": st.median(e2e) if e2e else None,
            "mean_s_per_report": st.mean(e2e) if e2e else None,
            "share_docs_with_request": (sum(1 for n in nreq if n) / len(nreq)) if nreq else None,
            "requests_total": sum(n for n in nreq if n) if nreq else None,
            "median_output_tokens_per_report": st.median(comp) if comp else None,
            "mean_output_tokens_per_report": st.mean(comp) if comp else None,
            "load_time_s": m.get("load_time_s"), "vram_peak_mib": m.get("vram_peak_mib_overall"),
            "server_rss_peak_gib": (m["server_rss_peak_bytes"] / 2**30) if m.get("server_rss_peak_bytes") else None}


def compare(base: dict[tuple, bool], other: dict[tuple, bool]) -> dict:
    rec = sum(1 for k, v in other.items() if v and not base.get(k, False))
    reg = sum(1 for k, v in base.items() if v and not other.get(k, False))
    return {"recoveries": rec, "regressions": reg, "net": rec - reg}


def run_analysis(runs: dict[str, Path], gts: dict[str, dict], job_of: dict[str, str], baseline: str | None,
                 coherent_only: bool = True) -> dict:
    """``gts``: doc id -> GT document; ``job_of``: doc id -> prediction stem (e.g. ``C101-L1__pdf``)."""
    out: dict = {"configurations": {}, "vs_baseline": {}}
    states: dict[str, dict[tuple, bool]] = {}
    for name, rd in runs.items():
        docs = []
        for doc_id, gt in gts.items():
            if coherent_only and gt.get("content_kind") not in ("coherent", "external"):
                continue
            job = job_of[doc_id]
            if not (rd / "predictions" / f"{job}.json").exists():
                job = f"{doc_id}__pdf"            # dataset-mode runs name predictions by document id
            f = rd / "predictions" / f"{job}.json"
            pred = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
            n_rows = len(_coerce_results(pred.get("output"))) if pred and isinstance(pred.get("output"), dict) else 0
            review = load_outcomes(rd, job, n_rows) if pred and pred.get("status") == "ok" else None
            a = analyse_document(gt, pred, review)
            a["doc_id"], a["content_id"], a["job"] = doc_id, gt["content_id"], job
            docs.append(a)
        states[name] = {(x["doc_id"], gid): ok for x in docs for gid, ok in x["row_state"].items()}
        out["configurations"][name] = {"rows": summarise(docs), "cost": costs(rd, [x["job"] for x in docs]),
                                       "per_document": [{k: v for k, v in x.items() if k != "row_state"} for x in docs]}
    if baseline in states:
        for name in runs:
            if name != baseline:
                out["vs_baseline"][name] = compare(states[baseline], states[name])
    return out


def decide(res: dict, on_demand: str, always: str) -> dict:
    """Decision rule fixed in D-DESIGN.md section 4 (before the fresh-set run). Refused on incomplete arms."""
    for name in (on_demand, always):
        bad = [x["doc_id"] for x in res["configurations"][name]["per_document"] if x["status"] != "ok"]
        if bad:
            raise SystemExit(f"decision refused: {name} has {len(bad)} jobs not ok ({', '.join(bad[:5])})")
    o, a = res["configurations"][on_demand]["rows"], res["configurations"][always]["rows"]
    d_abs = o["silent_per_100"] - a["silent_per_100"]
    d_rel = d_abs / o["silent_per_100"] if o["silent_per_100"] > 0 else 0.0
    gates = {"silent_abs>=0.5": d_abs >= 0.5, "silent_rel>=25%": d_rel >= 0.25,
             "critical_not_more": a["critical_total"] <= o["critical_total"],
             "review<=2x": a["review_rows_per_report"] <= 2 * o["review_rows_per_report"]}
    return {"choice": "D-always" if all(gates.values()) else "D-on-demand", "silent_abs_reduction": d_abs,
            "silent_rel_reduction": d_rel, "gates": gates}


def to_markdown(res: dict, title: str) -> str:
    lines = [f"# {title}", "", "Strict end-to-end, coherent documents. Silent = wrong or invented rows not marked for "
             "review, plus omitted rows.", "",
             "| configuration | rows correct % [95% CI] | silent errors /100 rows [95% CI] | wrong flagged | "
             "review rows / report | review precision | critical | failed jobs |", "|---|---|---|---|---|---|---|---|"]
    for name, c in res["configurations"].items():
        r = c["rows"]
        ci = r["record_correct_ci95"]
        sci = r["silent_ci95"]
        lines.append(f"| {name} | {r['record_correct_pct']:.1f}" + (f" [{100*ci[0]:.1f}-{100*ci[1]:.1f}]" if ci else "")
                     + f" | {r['silent_per_100']:.2f}" + (f" [{100*sci[0]:.2f}-{100*sci[1]:.2f}]" if sci else "")
                     + f" | {r['wrong_review'] + r['fabricated_review']} | {r['review_rows_per_report']:.2f} | "
                     + (f"{r['review_precision']:.2f}" if r["review_precision"] is not None else "n/a")
                     + f" | {r['critical_total']} | {r['n_failed']} |")
    lines += ["", "| configuration | median s / report | docs with LLM request | requests | median output tokens / "
              "report | load s | peak VRAM MiB | server RSS GiB |", "|---|---|---|---|---|---|---|---|"]
    for name, c in res["configurations"].items():
        k = c["cost"]

        def f(v, fmt="{:.1f}"):
            return fmt.format(v) if isinstance(v, (int, float)) else "n/a"
        lines.append(f"| {name} | {f(k['median_s_per_report'])} | {f(k['share_docs_with_request'], '{:.0%}')} | "
                     f"{f(k['requests_total'], '{:d}')} | {f(k['median_output_tokens_per_report'], '{:.0f}')} | "
                     f"{f(k['load_time_s'])} | {f(k['vram_peak_mib'], '{:d}')} | "
                     f"{f(k['server_rss_peak_gib'], '{:.2f}')} |")
    if res["vs_baseline"]:
        lines += ["", "| vs baseline | recoveries | regressions | net |", "|---|---|---|---|"]
        for name, v in res["vs_baseline"].items():
            lines.append(f"| {name} | {v['recoveries']} | {v['regressions']} | {v['net']} |")
    lines += ["", "| configuration | refiner failures (first extraction kept) | jobs not ok |", "|---|---|---|"]
    for name, c in res["configurations"].items():
        lines.append(f"| {name} | {c['cost']['refiner_failed']} | {c['cost']['jobs_not_ok']} |")
    if res.get("decision"):
        dd = res["decision"]
        lines += ["", f"Decision rule: **{dd['choice']}** (silent errors reduction {dd['silent_abs_reduction']:.2f} "
                  f"/100 rows, {100 * dd['silent_rel_reduction']:.0f}% relative; gates "
                  + ", ".join(f"{k}={'yes' if v else 'no'}" for k, v in dd["gates"].items()) + ")"]
    crit_keys = sorted({k for c in res["configurations"].values() for k in c["rows"]["critical"]})
    lines += ["", "| configuration | " + " | ".join(crit_keys) + " |", "|---" * (len(crit_keys) + 1) + "|"]
    for name, c in res["configurations"].items():
        lines.append(f"| {name} | " + " | ".join(str(c["rows"]["critical"].get(k, 0)) for k in crit_keys) + " |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--run", action="append", required=True, help="name=run_dir")
    ap.add_argument("--baseline", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", default="EXP-001 D analysis")
    ap.add_argument("--all-docs", action="store_true", help="include anomalous documents")
    ap.add_argument("--decide", default=None, help="on_demand_name,always_name: apply the decision rule")
    a = ap.parse_args()
    ds = Path(a.dataset)
    runs = {k: Path(v) for k, v in (r.split("=", 1) for r in a.run)}
    first = json.loads((next(iter(runs.values())) / "jobs.json").read_text(encoding="utf-8"))["jobs"]
    manifest_raw = (ds / "manifest.json").read_bytes()
    manifest_sha = hashlib.sha256(manifest_raw).hexdigest()
    listed = {f["path"]: f["sha256"] for f in json.loads(manifest_raw)["files"]}
    locks = set()
    for name, rd in runs.items():         # every arm must cover the same planned jobs of the same dataset
        jobs = json.loads((rd / "jobs.json").read_text(encoding="utf-8"))["jobs"]
        meta = json.loads((rd / "run.json").read_text(encoding="utf-8"))
        if jobs != first:
            raise SystemExit(f"{name}: job list differs from the first run")
        if meta.get("dataset_manifest_sha256") != manifest_sha:
            raise SystemExit(f"{name}: run was made on a different dataset manifest")
        if meta.get("pipeline") == "D-hybrid" and meta.get("split") in ("fresh", "external"):
            locks.add((meta.get("freeze") or {}).get("lock_sha256"))
    if len(locks) > 1 or None in locks:
        raise SystemExit("locked evaluation arms must all carry the same D lock")
    gts = {}
    for j in first:                       # reference bytes verified against the manifest before they are read
        rel = f"gt/{j['doc_id']}.json"
        raw = (ds / rel).read_bytes()
        if listed.get(rel) != hashlib.sha256(raw).hexdigest():
            raise SystemExit(f"{rel}: reference file differs from the dataset manifest")
        gts[j["doc_id"]] = json.loads(raw)
    job_of = {d: f"{d}__pdf" for d in gts}
    res = run_analysis(runs, gts, job_of, a.baseline, coherent_only=not a.all_docs)
    if a.decide:
        res["decision"] = decide(res, *a.decide.split(","))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=False)
    (out / "analysis.json").write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8", newline="\n")
    (out / "analysis.md").write_text(to_markdown(res, a.title), encoding="utf-8", newline="\n")
    print(to_markdown(res, a.title))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
