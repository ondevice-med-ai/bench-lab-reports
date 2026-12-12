# EXP-001 | LabSynth v1 development split | Hybrid reviewer comparison

Strict end-to-end, coherent documents. Silent = wrong or invented rows not marked for review, plus omitted rows.

| configuration | rows correct % [95% CI] | silent errors /100 rows [95% CI] | wrong flagged | review rows / report | review precision | critical | failed jobs |
|---|---|---|---|---|---|---|---|
| C-geo | 98.3 [95.2-99.9] | 0.00 [0.00-0.00] | 81 | 3.50 | 0.96 | 91 | 0 |
| D-geo-ondemand-gemma4-e2b | 99.4 [98.2-100.0] | 0.00 [0.00-0.00] | 63 | 2.75 | 0.95 | 67 | 0 |
| D-geo-always-gemma4-e2b | 99.4 [97.9-100.0] | 0.00 [0.00-0.00] | 67 | 3.33 | 0.84 | 71 | 0 |
| D-geo-ondemand-qwen3.5-4b | 99.4 [98.1-100.0] | 0.00 [0.00-0.00] | 37 | 1.67 | 0.93 | 41 | 0 |

| configuration | median s / report | docs with LLM request | requests | median output tokens / report | load s | peak VRAM MiB | server RSS GiB |
|---|---|---|---|---|---|---|---|
| C-geo | 0.0 | 0% | 0 | 0 | 0.0 | n/a | n/a |
| D-geo-ondemand-gemma4-e2b | 4.7 | 100% | 24 | 308 | 3.1 | 1801 | 2.85 |
| D-geo-always-gemma4-e2b | 13.9 | 100% | 24 | 912 | 3.1 | 1801 | 3.79 |
| D-geo-ondemand-qwen3.5-4b | 4.7 | 100% | 24 | 171 | 3.4 | 3537 | 5.79 |

| vs baseline | recoveries | regressions | net |
|---|---|---|---|
| D-geo-ondemand-gemma4-e2b | 7 | 0 | 7 |
| D-geo-always-gemma4-e2b | 7 | 0 | 7 |
| D-geo-ondemand-qwen3.5-4b | 7 | 0 | 7 |

| configuration | refiner failures (first extraction kept) | jobs not ok |
|---|---|---|
| C-geo | 0 | 0 |
| D-geo-ondemand-gemma4-e2b | 0 | 0 |
| D-geo-always-gemma4-e2b | 0 | 0 |
| D-geo-ondemand-qwen3.5-4b | 0 | 0 |

Decision rule: **D-on-demand** (silent errors reduction 0.00 /100 rows, 0% relative; gates silent_abs>=0.5=no, silent_rel>=25%=no, critical_not_more=no, review<=2x=yes)

| configuration | analyte_wrong | context_wrong | misattribution | range_fabricated | range_missing | range_wrong | row_fabricated | row_omitted | unit_fabricated | unit_missing | unit_wrong | value_missing | value_wrong |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| C-geo | 0 | 0 | 0 | 6 | 0 | 5 | 70 | 0 | 0 | 6 | 0 | 0 | 4 |
| D-geo-ondemand-gemma4-e2b | 0 | 0 | 0 | 2 | 0 | 2 | 59 | 0 | 0 | 2 | 0 | 0 | 2 |
| D-geo-always-gemma4-e2b | 0 | 0 | 0 | 2 | 0 | 2 | 63 | 0 | 0 | 3 | 0 | 0 | 1 |
| D-geo-ondemand-qwen3.5-4b | 0 | 0 | 0 | 4 | 0 | 0 | 33 | 0 | 0 | 0 | 0 | 0 | 4 |

## Interpretation and scope

Development results for 24 coherent synthetic reports (632 reference rows). Both on-demand reviewers recovered seven rows versus C-geo with zero regressions. Qwen reduced flagged rows from 66 to 40 versus Gemma, at higher measured memory use. Review counts measure workload by proxy. Human review time and phone compatibility remain unmeasured.

The original holdout is documented in ../2026-12-02_exp001-holdout/report.md. The fresh comparison of C-geo and both on-demand reviewers is pending. Freeze the implementations and evaluation before running it.

## Proposed local benchmark

Use the same versioned synthetic PDFs, locked models and scorer across devices. Record device, OS, available memory, runtime, backend and quantization. For each configuration report attempted and completed jobs, startup failures, crashes and out-of-memory events. Record cold model load separately from warm end-to-end latency (median and p95); compare the first and last reports in repeated batches. Measure peak whole-app memory and GPU memory where exposed, and record thermal state and energy per batch where available. Keep unavailable metrics explicitly missing.

For each device report strict row accuracy, silent errors per 100 reference rows, omissions, fabricated rows, review rows per report and paired recoveries/regressions against C-geo. Report numerators and denominators, including failed documents. Use document-level uncertainty intervals for quality comparisons. Record actual review time separately if measured by a human.
