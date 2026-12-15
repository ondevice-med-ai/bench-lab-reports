"""``omai d-run`` / ``omai d-lock``: run a family-D configuration (C-geo, D-on-demand, D-always) on the pdf
rendition, then score it; write and verify the pre-evaluation lock of every file that defines D.

Same safeguards as ``omai run``: documents only from ``<dataset>/docs`` (sha256 checked against the manifest when
the run is planned and again when each file is read), raw refiner responses persisted before parsing, one request
at a time, failures recorded and never dropped. A refiner failure of any kind (HTTP error, timeout, dead server,
truncated or invalid answer) keeps the deterministic first extraction with its signals open. The holdout split is
refused: D is evaluated on the fresh LabSynth set and on the private real reports, and both require the lock.
"""

from __future__ import annotations

import fnmatch
import glob
import hashlib
import json
import os
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from ..envinfo import redact_home, snapshot
from ..fetch import model_path, runtime_dir, server_executable, sha256, verify_runtime
from ..runner import REPO, _dir_bytes, _per_page_seconds, _source_page_count, _verify_input_documents, _write
from ..runtime.llamacpp import GpuSampler, LlamaServer, ServerConfig, TreeRssSampler
from ..scoring.cli import load_schema, score_run
from .pipeline import run_document
from .refine import DELTA_SCHEMA

PIPELINE = "D-hybrid"
LOCK_ID = "d-lock-2"
LOCKED_SPLITS = ("fresh", "external")
#: The only dataset each in-repository split may be read from (a document re-listed under ``dev`` elsewhere would
#: otherwise run without the lock).
REGISTERED_DATASETS = {"dev": "datasets/labsynth/v1", "fresh": "datasets/labsynth/v1-fresh"}
HYBRID_CONFIGS = "experiments/EXP-001/configs/hybrid/*.json"
#: Every file whose content can change a D result or its evaluation (globs relative to the repository). The model,
#: runtime and prompt files named by any hybrid configuration are added by :func:`_config_dependencies`.
LOCK_GLOBS = [
    "src/omai/geo/*.py", "src/omai/hybrid/*.py", "src/omai/schemas/*.json", "src/omai/scoring/*.py",
    "src/omai/runner.py", "src/omai/fetch.py", "src/omai/envinfo.py", "src/omai/runtime/llamacpp.py",
    "src/omai/cli.py", HYBRID_CONFIGS, "experiments/EXP-001/d_analysis.py", "experiments/EXP-001/D-DESIGN.md",
    "datasets/labsynth/v1/manifest.json", "datasets/labsynth/v1-fresh/manifest.json", "pyproject.toml", "uv.lock",
]


def _rel(p: Path) -> str | None:
    rp, repo = p.resolve(), REPO.resolve()
    return rp.relative_to(repo).as_posix() if rp.is_relative_to(repo) else None


def _config_dependencies(configs: list[str]) -> list[str]:
    """Model, runtime, prompt and schema files named by the hybrid configurations (all of them, plus ``configs``)."""
    deps: set[str] = set()
    for c in sorted(set(glob.glob(str(REPO / HYBRID_CONFIGS))) | {str(REPO / c) if not Path(c).is_absolute() else c
                                                                  for c in configs}):
        if _rel(Path(c)) is None:
            raise SystemExit(f"configuration outside the repository cannot be locked: {redact_home(c)}")
        cfg = json.loads(Path(c).read_text(encoding="utf-8"))
        for key in ("model_config", "runtime_config", "prompt"):
            if cfg.get(key):
                if not (REPO / cfg[key]).is_file():
                    raise SystemExit(f"{_rel(Path(c))}: {key} {cfg[key]} does not exist")
                deps.add(cfg[key])
    return sorted(deps)


def lock_digests(extra: list[str] | None = None) -> dict[str, str]:
    files: set[str] = set()
    for pattern in LOCK_GLOBS + _config_dependencies(list(extra or [])):
        for p in glob.glob(str(REPO / pattern)):
            files.add(_rel(Path(p)))
    return {f: sha256(REPO / f) for f in sorted(files)}


def _runtime_digests() -> dict[str, str | None]:
    """Installed runtime of every runtime configuration: digest of its verified file manifest (outside the repo)."""
    out: dict[str, str | None] = {}
    for c in sorted(glob.glob(str(REPO / HYBRID_CONFIGS))):
        rc = json.loads(Path(c).read_text(encoding="utf-8")).get("runtime_config")
        if rc and rc not in out:
            rdir = runtime_dir(json.loads((REPO / rc).read_text(encoding="utf-8")))
            out[rc] = verify_runtime(rdir)["manifest_sha256"] if rdir.exists() else None
    return out


def write_lock(out: Path, configs: list[str]) -> Path:
    rel = _rel(out)
    if rel is not None and any(fnmatch.fnmatch(rel, g) for g in LOCK_GLOBS + _config_dependencies(configs)):
        raise SystemExit("the lock file must not match a locked pattern (use experiments/EXP-001/locks/)")
    lock = {"lock_id": LOCK_ID, "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
            "files": lock_digests(configs), "runtime": _runtime_digests()}
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with out.open("x", encoding="utf-8", newline="\n") as fh:     # write once, even with concurrent creators
            fh.write(json.dumps(lock, indent=2, ensure_ascii=False) + "\n")
    except FileExistsError:
        raise SystemExit(f"{out} exists; a lock is written once (make a new one with a new name)") from None
    print(f"lock written: {out} ({len(lock['files'])} files)")
    return out


def verify_lock(lock_path: Path, configs: list[str], runtime_config: str | None) -> dict:
    raw = lock_path.read_bytes()
    lock = json.loads(raw)
    if lock.get("lock_id") != LOCK_ID or not isinstance(lock.get("files"), dict):
        raise SystemExit(f"not a {LOCK_ID} lock: {lock_path}")
    now = lock_digests(configs)
    changed = sorted(f for f in set(lock["files"]) | set(now) if lock["files"].get(f) != now.get(f))
    if changed:
        raise SystemExit("D lock violated, files differ from the lock: " + ", ".join(changed[:20]))
    if runtime_config is not None:
        rc = _rel(Path(runtime_config)) or runtime_config
        locked = (lock.get("runtime") or {}).get(rc)
        got = verify_runtime(runtime_dir(json.loads(Path(runtime_config).read_text(encoding="utf-8"))))
        if locked is None or got["manifest_sha256"] != locked:
            raise SystemExit(f"D lock violated: installed runtime of {rc} differs from the lock")
    return {"lock_file": _rel(lock_path) or redact_home(str(lock_path)),
            "lock_sha256": hashlib.sha256(raw).hexdigest(), "n_files": len(lock["files"])}


def run(config_path: Path, dataset: Path, split: str, out_root: Path, docs: list[str] | None,
        limit: int | None, lock_path: Path | None = None) -> Path:
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    if cfg.get("pipeline") != PIPELINE:
        raise SystemExit(f"d-run runs {PIPELINE} configurations only")
    if split == "holdout":
        raise SystemExit("D is not run on the holdout split (D-DESIGN.md section 4)")
    freeze = None
    if split in LOCKED_SPLITS:
        if lock_path is None:
            raise SystemExit(f"split {split!r} requires --lock (D-DESIGN.md section 4)")
        if docs or limit:
            raise SystemExit("locked evaluation runs are complete runs: --docs and --limit are not allowed")
        freeze = verify_lock(lock_path, [str(config_path)], cfg.get("runtime_config") if cfg["routing"] != "none"
                             else None)
    registered = REGISTERED_DATASETS.get(split)
    if registered is not None and dataset.resolve() != (REPO / registered).resolve():
        raise SystemExit(f"split {split!r} is read from {registered} only")
    if split == "external" and _rel(dataset) is not None:
        raise SystemExit("the external split is read from a dataset outside the repository")
    if split == "external" and out_root.resolve().is_relative_to(REPO.resolve()):
        raise SystemExit("private reports: --out must be outside the repository (raw text of the reports)")
    mode = cfg["routing"]
    theta = float(cfg.get("theta", 0.5))
    manifest_bytes = (dataset / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    listed = {f["path"]: f["sha256"] for f in manifest["files"]}
    selected = [d for d in manifest["documents"] if d["split"] == split and (not docs or d["doc_id"] in docs)]
    if docs and len(selected) != len(set(docs)):
        raise SystemExit(f"some requested documents are not in split {split}")
    jobs = [(d["doc_id"], "pdf") for d in selected]
    if limit:
        jobs = jobs[:limit]
    if not jobs:
        raise SystemExit("nothing to run")
    input_documents = _verify_input_documents(dataset, manifest, PIPELINE, jobs)
    has_reference = (dataset / "gt").is_dir()

    use_llm = mode != "none"
    mcfg = rcfg = scfg = prompt = schema = None
    used_model_files: list[Path] = []
    runtime_check = None
    if use_llm:
        mcfg = json.loads(Path(cfg["model_config"]).read_text(encoding="utf-8"))
        rcfg = json.loads(Path(cfg["runtime_config"]).read_text(encoding="utf-8"))
        if rcfg.get("runtime_engine", "llama.cpp") != "llama.cpp":
            raise SystemExit("D runs on llama.cpp only (constrained decoding of d-delta-1)")
        weights = model_path(mcfg, "weights")
        if not weights.exists():
            raise SystemExit(f"missing {weights}; run: uv run omai fetch-model --config {cfg['model_config']}")
        if sha256(weights) != mcfg["weights"]["sha256"]:
            raise SystemExit(f"sha256 mismatch for {weights}")
        used_model_files = [weights]
        rdir = runtime_dir(rcfg)
        runtime_check = verify_runtime(rdir)
        scfg = ServerConfig(executable=server_executable(rdir), model=weights, mmproj=None,
                            ctx_size=mcfg["server"]["ctx_size"], gpu_layers=mcfg["server"]["gpu_layers"],
                            extra_args=list(mcfg["server"]["extra_args"]))
        prompt = Path(cfg["prompt"]).read_text(encoding="utf-8")
        schema = load_schema(cfg.get("delta_schema", DELTA_SCHEMA))

    run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}_{cfg['id']}_{split}_{uuid.uuid4().hex[:6]}"
    run_dir = out_root / run_id
    for sub in ("predictions", "d_trace", "responses"):
        (run_dir / sub).mkdir(parents=True, exist_ok=True)
    dec = cfg.get("decoding") or {}
    meta = {
        "run_id": run_id, "kind": "development" if split == "dev" else "evaluation", "official": False,
        "pipeline": PIPELINE, "routing": mode, "theta": theta, "run_config": cfg,
        "run_config_sha256": sha256(config_path), "model_config": mcfg, "runtime_config": rcfg,
        "runtime_engine": "llama.cpp" if use_llm else None, "runtime_check": runtime_check,
        "server_args": scfg.args(0)[1:] if scfg else [],
        "prompt_file": cfg.get("prompt") if use_llm else None,
        "prompt_sha256": sha256(Path(cfg["prompt"])) if use_llm else None,
        "output_schema": cfg["output_schema"], "delta_schema": cfg.get("delta_schema", DELTA_SCHEMA),
        "d_files_sha256": lock_digests([str(config_path)]), "dataset": dataset.as_posix(),
        "dataset_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(), "split": split,
        "input_documents": input_documents, "renditions": ["pdf"], "n_jobs": len(jobs), "repeats": 1,
        "freeze": freeze, "has_reference": has_reference,
        "decoding": ({"temperature": 0, "top_k": 1, **dec, "json_schema_constrained": True} if use_llm else None),
        "blank_control": "not applicable: a PDF without a text layer yields no lines, and route-1 makes no request "
                         "for a document without lines in any mode",
        "started_utc": datetime.now(UTC).isoformat(timespec="seconds"), "environment": snapshot(REPO),
    }
    measurements: dict = {"disk": {"model_files_bytes": sum(p.stat().st_size for p in used_model_files),
                                   "runtime_dir_bytes": _dir_bytes(runtime_dir(rcfg)) if use_llm else 0,
                                   "python_env_bytes": _dir_bytes(Path(sys.prefix))},
                          "load_time_s": 0.0, "n_requests": 0, "n_http_requests": 0, "n_refiner_failed": 0}
    measurements["disk"]["deployment_bytes"] = (measurements["disk"]["model_files_bytes"]
                                               + measurements["disk"]["runtime_dir_bytes"])
    # the ledger is written only after every fallible setup step: from here on each planned job gets a record
    _write(run_dir / "run.json", meta)
    _write(run_dir / "jobs.json", {"jobs": [{"doc_id": d, "rendition": r} for d, r in jobs], "repeats": 1})
    done: set[str] = set()
    current: dict = {}
    state: dict = {"gpu": None, "srv": None}

    def refiner(messages: list[dict]) -> dict:
        """Never raises: every failure is a response with a non-ok status (the first extraction is kept)."""
        srv, gpu = state["srv"], state["gpu"]
        if not srv.alive():
            res = {"status": "server_dead", "error": srv.exit_description(), "raw_output": None,
                   "finish_reason": None, "wall_s": 0.0, "usage": None}
        else:
            try:
                measurements["n_http_requests"] += 1
                res = srv.chat(messages, json_schema=schema, max_tokens=dec["max_tokens"], seed=dec["seed"],
                               timeout_s=dec.get("timeout_s", 900))
                res["vram_peak_mib"] = gpu.peak_between(res["t0"], res["t1"])
                res["rss_peak_bytes"] = srv.rss.peak_between(res["t0"], res["t1"]) if srv.rss else None
            except Exception as exc:     # malformed envelope, unexpected client error
                res = {"status": "error", "error": repr(exc), "raw_output": None, "finish_reason": None,
                       "wall_s": 0.0, "usage": None}
        res["phase"] = "first_request_after_load" if measurements["n_requests"] == 0 else "subsequent"
        measurements["n_requests"] += 1
        _write(run_dir / "responses" / f"{current['job']}__a1_p1.json", res)   # persisted before parsing
        current["response"] = res
        return res

    def process_all() -> None:
        for i, (doc_id, rendition) in enumerate(jobs, start=1):
            job = f"{doc_id}__{rendition}"
            current.clear()
            current["job"] = job
            rel = f"docs/pdf/{doc_id}.pdf"
            pdf = dataset / rel
            try:
                if sha256(pdf) != listed.get(rel):
                    raise RuntimeError(f"document changed after planning: {rel}")
                output, trace, timing = run_document(pdf, mode, prompt, refiner if use_llm else None, theta,
                                                      wrapped_ranges=cfg.get("wrapped_ranges", False))
                n_pages = _source_page_count(manifest, doc_id)
                timing["end_to_end_s_per_page"] = _per_page_seconds(timing["end_to_end_s"], n_pages)
                resp = current.get("response")
                timing["first_request_after_load"] = bool(resp and resp.get("phase") == "first_request_after_load")
                measurements["n_refiner_failed"] += int(trace["refiner_failed"])
                trace_raw = json.dumps(trace, ensure_ascii=False, indent=1, sort_keys=True)
                (run_dir / "d_trace" / f"{job}.json").write_text(trace_raw + "\n", encoding="utf-8", newline="\n")
                pred = {"doc_id": doc_id, "rendition": rendition, "status": "ok",
                        "raw_output": json.dumps(output, ensure_ascii=False, separators=(",", ":")),
                        "output": output, "row_pages": None, "pages": [resp] if resp else [],
                        "n_pages": n_pages, "timing": timing, "wall_s": timing["end_to_end_s"],
                        "d_route_scope": trace["route"]["scope"], "d_status_counts": trace["status_counts"],
                        "d_refiner_failed": trace["refiner_failed"],
                        "d_trace_sha256": sha256(run_dir / "d_trace" / f"{job}.json")}
            except Exception as exc:   # a failing job is a result, never dropped
                pred = {"doc_id": doc_id, "rendition": rendition, "status": "error", "error": repr(exc),
                        "raw_output": None, "output": None}
            _write(run_dir / "predictions" / f"{job}.json", pred)
            done.add(job)
            n = len(pred["output"]["results"]) if pred.get("output") else None
            print(f"[{i}/{len(jobs)}] {doc_id}: {pred['status']}, {pred.get('wall_s', 0):.1f}s, results={n}, "
                  f"route={pred.get('d_route_scope')}, refiner_failed={pred.get('d_refiner_failed')}", flush=True)

    pipeline_rss = None
    failure: BaseException | None = None
    try:
        pipeline_rss = TreeRssSampler([os.getpid()])
        pipeline_rss.start()
        if use_llm:
            gpu = state["gpu"] = GpuSampler()
            state["srv"] = LlamaServer(scfg, run_dir / "llama-server.log", gpu)
            gpu.start()
            deadline = time.perf_counter() + 10
            while len(gpu.samples) < 3 and time.perf_counter() < deadline and not gpu.error:
                time.sleep(0.2)
            measurements["idle_vram_mib_before_load"] = max((v for _, v in gpu.samples), default=None)
            t_start = time.perf_counter()
            with state["srv"]:
                measurements["load_time_s"] = state["srv"].load_time_s
                measurements["vram_peak_mib_during_load"] = gpu.peak_between(t_start, time.perf_counter())
                process_all()
        else:
            process_all()
    except BaseException as exc:
        failure = exc
        measurements["failure"] = repr(exc)
    finally:
        for doc_id, rendition in jobs:          # one terminal record per planned job
            if f"{doc_id}__{rendition}" not in done:
                _write(run_dir / "predictions" / f"{doc_id}__{rendition}.json",
                       {"doc_id": doc_id, "rendition": rendition, "status": "not_run",
                        "error": repr(failure) if failure else "not reached", "raw_output": None, "output": None})
        try:
            if pipeline_rss is not None:
                pipeline_rss.stop()
                measurements["pipeline_rss_peak_bytes"] = max((v for _, v in pipeline_rss.samples), default=None)
            if state["gpu"] is not None:
                gpu = state["gpu"]
                gpu.stop()
                srv = state["srv"]
                measurements["server_rss_peak_bytes"] = (max((v for _, v in srv.rss.samples), default=None)
                                                         if srv is not None and srv.rss else None)
                measurements["gpu_sampling_error"] = gpu.error
                measurements["vram_peak_mib_overall"] = max((v for _, v in gpu.samples), default=None)
                idle = measurements.get("idle_vram_mib_before_load")
                if measurements["vram_peak_mib_overall"] is not None and idle is not None:
                    measurements["vram_delta_mib_overall"] = measurements["vram_peak_mib_overall"] - idle
        except Exception as exc:                 # cleanup never hides the run record
            measurements["cleanup_error"] = repr(exc)
        meta["d_trace_sha256"] = {p.name: sha256(p) for p in sorted((run_dir / "d_trace").glob("*.json"))}
        meta |= {"measurements": measurements, "finished_utc": datetime.now(UTC).isoformat(timespec="seconds")}
        _write(run_dir / "run.json", meta)
        for log in sorted(run_dir.glob("*.log")):
            log.write_text(redact_home(log.read_text(encoding="utf-8", errors="replace")), encoding="utf-8",
                           newline="\n")
    if failure is not None:
        raise failure
    if has_reference:
        score_run(run_dir, dataset)           # errors propagate: a scoring failure is never silent
    else:
        measurements["scoring"] = "skipped: dataset has no reference (scored separately, aggregates only)"
        _write(run_dir / "run.json", meta)
    print(f"run dir: {run_dir}")
    return run_dir


def register(sub) -> None:
    p = sub.add_parser("d-run", help="run a family-D configuration (C-geo / D-on-demand / D-always) and score it")
    p.add_argument("--config", required=True, help="experiments/EXP-001/configs/hybrid/<id>.json")
    p.add_argument("--dataset", default="datasets/labsynth/v1")
    p.add_argument("--split", default="dev", choices=["dev", "fresh", "external"])
    p.add_argument("--out", required=True, help="parent directory of the run directory")
    p.add_argument("--docs", default=None, help="comma-separated doc ids (default: whole split)")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--lock", default=None, help="D lock file (required for the fresh and external splits)")
    p.set_defaults(func=lambda a: run(Path(a.config), Path(a.dataset), a.split, Path(a.out),
                                      a.docs.split(",") if a.docs else None, a.limit,
                                      Path(a.lock) if a.lock else None) and 0)
    q = sub.add_parser("d-lock", help="write the pre-evaluation lock of every file that defines D")
    q.add_argument("--out", required=True,
                   help="new lock file outside the locked patterns, e.g. experiments/EXP-001/locks/D-LOCK-1.json")
    q.set_defaults(func=lambda a: write_lock(Path(a.out), []) and 0)
