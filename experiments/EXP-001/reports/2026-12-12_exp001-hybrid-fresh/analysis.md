# EXP-001 | LabSynth fresh | Hybrid reviewers

Both reviewers correctly extracted all 720 reference rows, recovering two reference ranges over C-geo with zero regressions. Gemma produced 89 extra rows and Qwen produced 49; all were flagged. Including one correct row flagged by each reviewer, the review queue fell from 90 rows with Gemma to 50 with Qwen (44.4% fewer). Phone compatibility and actual human review time remain unmeasured.

Strict end-to-end, coherent documents. Silent = wrong or invented rows not marked for review, plus omitted rows.

| configuration | rows correct % [95% CI] | silent errors /100 rows [95% CI] | wrong flagged | review rows / report | review precision | critical | failed jobs |
|---|---|---|---|---|---|---|---|
| C-geo | 99.7 [99.4-100.0] | 0.00 [0.00-0.00] | 99 | 4.17 | 0.99 | 99 | 0 |
| D-geo-ondemand-gemma4-e2b | 100.0 [100.0-100.0] | 0.00 [0.00-0.00] | 89 | 3.75 | 0.99 | 89 | 0 |
| D-geo-ondemand-qwen3.5-4b | 100.0 [100.0-100.0] | 0.00 [0.00-0.00] | 49 | 2.08 | 0.98 | 49 | 0 |

| configuration | median s / report | docs with LLM request | requests | median output tokens / report | load s | peak VRAM MiB | server RSS GiB |
|---|---|---|---|---|---|---|---|
| C-geo | 0.0 | 0% | 0 | 0 | 0.0 | n/a | n/a |
| D-geo-ondemand-gemma4-e2b | 5.7 | 100% | 24 | 404 | 3.0 | 1801 | 2.78 |
| D-geo-ondemand-qwen3.5-4b | 6.1 | 100% | 24 | 225 | 3.5 | 3537 | 5.94 |

| vs baseline | recoveries | regressions | net |
|---|---|---|---|
| D-geo-ondemand-gemma4-e2b | 2 | 0 | 2 |
| D-geo-ondemand-qwen3.5-4b | 2 | 0 | 2 |

| configuration | refiner failures (first extraction kept) | jobs not ok |
|---|---|---|
| C-geo | 0 | 0 |
| D-geo-ondemand-gemma4-e2b | 0 | 0 |
| D-geo-ondemand-qwen3.5-4b | 0 | 0 |

| configuration | analyte_wrong | context_wrong | misattribution | range_fabricated | range_missing | range_wrong | row_fabricated | row_omitted | unit_fabricated | unit_missing | unit_wrong | value_missing | value_wrong |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| C-geo | 0 | 0 | 0 | 0 | 0 | 2 | 97 | 0 | 0 | 0 | 0 | 0 | 0 |
| D-geo-ondemand-gemma4-e2b | 0 | 0 | 0 | 0 | 0 | 0 | 89 | 0 | 0 | 0 | 0 | 0 | 0 |
| D-geo-ondemand-qwen3.5-4b | 0 | 0 | 0 | 0 | 0 | 0 | 49 | 0 | 0 | 0 | 0 | 0 | 0 |

## Scope and reproducibility

Full-run completions: C-geo 32/32, D-geo-ondemand-gemma4-e2b 32/32, D-geo-ondemand-qwen3.5-4b 32/32. The prespecified primary analysis includes 24 coherent synthetic PDFs (6 underlying contents in four layouts, 720 reference rows). The other eight synthetic PDFs are outside the primary denominator. New contents use the same generator and layouts as development. Timing and memory refer to a plugged-in Windows 11 PC with a GeForce RTX 4050 Laptop GPU. VRAM is the observed device peak and RSS is the server process tree. Review counts are a proxy for human effort.

Freeze commit: acdb120545c20a01e11c79104985df6429ba3997. See manifest.json for run identifiers and SHA-256 digests.
