# EXP-001 - Local AI pipelines for laboratory report extraction

**Question.** On a consumer laptop, how faithfully and at what cost do different local pipelines extract the
results printed on a laboratory report (analyte, value, unit, reference range, flag)?

## Design

![EXP-001 design: inputs, four pipeline families, shared OCR artefact, independent scoring](../../docs/assets/exp-001/exp001-workflow.png)

- **Data:** synthetic lab reports from [labsynth v1](../../datasets/labsynth/v1/README.md), 16 contents x 4 layouts, each
  as a native PDF, a clean page image (PNG) and a simulated scan. Ground truth is generated before rendering.
- **Pipelines:** **A** a vision-language model reads the page image; **B-text** the same models read the PDF's native
  text layer (a control without OCR); **B-OCR** the same models read OCR text; **C** deterministic rules read the very
  same OCR text, without any LLM. Blind batch: Gemma 4 E2B and Qwen3.5-4B (4-bit), llama.cpp; OCR: RapidOCR.
  Retrospective extensions: MedGemma 2 E4B (llama.cpp), Inkling 2 Mini (llama.cpp and Strata), Qwen4-35B-A3B
  (Strata, PDF text only).
- **Hardware:** one laptop, NVIDIA RTX 4050 Laptop GPU (6 GB VRAM), 16 GB RAM, Windows 11; one run at a time.
- **Procedure:** development on 8 contents (dev split); configuration frozen (tag `exp001-freeze-1`); one official run
  per configuration on the 8 held-out contents (holdout split), scored automatically.
  Each extension was frozen under its own tag and run once on the same holdout after its answers were published
  (a retrospective reference set, not a blind test).
- Details: [protocol](PROTOCOL.md) - [runbook](RUNBOOK.md) - [reference laptop](ENVIRONMENT.md) - [decisions](../../docs/decisions/).

## Results

All configurations, grouped by input, with accuracy, critical errors, failures, cost and safety signals:
**[RESULTS.md](RESULTS.md)**. Machine-generated report for all configurations:
[`reports/2026-12-11_exp001-all-configurations/`](reports/2026-12-11_exp001-all-configurations/report.md).

![Rows read correctly and seconds per report, all configurations, grouped by model](reports/2026-12-11_exp001-all-configurations/figure.png)

## How to read these results

- **Rows read correctly:** share of the printed result rows whose analyte is identified (with its panel where the
  name is ambiguous) and whose value, unit, reference range and flag are all right (accepted equivalent forms count).
  A row with a single wrong field counts as wrong.
- **Compare within the same input.** Each input gives the pipelines different material (text layer, clean image, scan),
  so rows with different inputs answer different questions. The PNG of a report is the rendering of its PDF.
- **Intervals.** The 95% interval comes from resampling the 6 holdout contents; it is wide. These intervals describe each configuration separately. A difference between configurations requires a paired comparison.
- **Critical errors** count error events that could change the meaning of a result (wrong or missing value, unit or
  range, value attributed to the wrong analyte, rows omitted or invented), among the reports that were scored; one row
  can carry more than one. Missing, wrong or invented high/low flags are counted separately in the full report.
- **Failed jobs** are requests that produced no valid output; their rows are kept in the denominator as missed.
  The full report also shows how many reports fell below 50% of rows correct (a failed job counts as 0%).
- **Seconds per report:** median end-to-end time on this laptop for warm, successful jobs. LLM pipelines run on the GPU;
  C runs on the CPU. Peak memory is in the full report.
- **Context to keep in mind:** the reports are synthetic and not clinically reviewed; the holdout uses new contents but
  the same 4 layouts, for which C's rules were written; the "scan" is a mild simulation (small rotation and noise);
  the GGUF models use 1- to 4-bit quantisation and Qwen4 uses Strata Compact; the LLM prompt also asked to report inconsistencies, a task C does not do.

## More

- [Findings and limitations](RESULTS.md) - our reading of the results and what the design favours.
- Full machine-generated reports: [all configurations](reports/2026-12-11_exp001-all-configurations/report.md) (tables,
  anomaly subset, per-layout results, cost and memory, provenance) - [blind holdout](reports/2026-12-02_exp001-holdout/report.md) -
  [dev appendix](reports/2026-12-02_exp001-dev-appendix/report.md) -
  [external check on an unseen layout (GritWorks)](reports/2026-12-02_exp001-external-gritworks/report.md).
- Raw runs: [`runs/official/`](runs/official/), [`runs/dev/`](runs/dev/), [`runs/external/`](runs/external/).
