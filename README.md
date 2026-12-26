# Lab report reading benchmark

**How well can AI models and simple programs read a laboratory report on an ordinary laptop, without sending it anywhere?**

This repository measures it: synthetic reports, known answers, one scorer for everyone, and all raw outputs published. It compares methods and is not a package to install. It is part of [OnDevice Med AI](https://github.com/ondevice-med-ai).

| | |
|---|---|
| **The task** | [TASK.md](TASK.md): what goes in, what must come out, what counts as an error |
| **The data** | [LabSynth v1](datasets/labsynth/v1/README.md): 64 synthetic reports in English, each as PDF, clean image and simulated scan |
| **The results** | [EXP-001](experiments/EXP-001/README.md), the first experiment: 15 combinations of model, input and software |

## Results so far

![Rows read correctly and seconds per report, all configurations](experiments/EXP-001/reports/2026-12-11_exp001-all-configurations/figure.png)

Every configuration read the same 24 reports (656 result rows) on one laptop with 6 GB of graphics memory. A row is correct only if test, value, unit, reference range and flag are all right.

- **From the text inside a PDF, larger or medical models read almost every row,** but slowly: Inkling 2 Mini read all 656 in 219–353 seconds per report, MedGemma 2 E4B 653 in 52 seconds.
- **From images, OCR and fixed rules without any AI model read about 91% of the rows in 4 seconds.** The rules were written for these four layouts, so expect less on others.
- **Accuracy is not safety.** On a blank page, one model invented 47 results. On images, it also silently replaced 2 of 40 deliberately abnormal values.

The sample is small (6 different report contents), and some models were tested after the answers were public. Read the [full results and limitations](experiments/EXP-001/RESULTS.md) before quoting a number.

## What is still missing

Phone photos, layouts the rules have never seen, and languages other than English. These are the [open questions](TASK.md#open-questions), and the most useful place to help.

## Contribute

- **Without code:** open an issue. Clinicians can tell us which errors would matter most, and which reports look unrealistic.
- **Found a mistake** in the data, the scoring or the text: open an issue with the file and the reason. Published data and results never change; a correction becomes a new version.
- **With a study or a synthetic case:** run `uv run bench new-study <slug>` or `uv run bench new-case <slug> --dataset labsynth/v2`, then open a pull request. New methods can be submitted once LabSynth v2 and its scorer are ready.
- **With other code:** open an issue first, so that we can agree on the change. Coding agents start from [AGENTS.md](AGENTS.md).

Use synthetic data only. The rules shared by all our benchmarks are in [methodology](https://github.com/ondevice-med-ai/methodology).

## Run it

You need [uv](https://docs.astral.sh/uv/). No graphics card or model is needed for these commands.

```bash
uv sync --frozen
uv run bench validate                                                # structure of the repository
uv run pytest                                                        # tests of the generator and the scorer
uv run omai synth-verify --config datasets/labsynth/v1/config.json   # rebuild the dataset and compare it
uv run omai score <run_dir> --dataset datasets/labsynth/v1           # score a run again
```

To run the models, follow the [runbook](experiments/EXP-001/RUNBOOK.md).

## Where things are

| Path | Content |
|---|---|
| `datasets/labsynth/` | Synthetic reports and their answers |
| `src/omai/`, `tests/` | Report generator, runners, scorer and report builder |
| `bench.yaml` | Stage, version of the shared standard, planned datasets |
| `experiments/EXP-001/` | Archive of the first experiment: protocol, configurations, raw runs and results |
| `docs/` | Design decisions and notebook of EXP-001 |

## Contact

Questions or ideas: [matteo.lai.97@gmail.com](mailto:matteo.lai.97@gmail.com). For errors and proposals, please open an issue, so that others can see it. **Never send patient data**, by email or in an issue.

---

Code is under [Apache-2.0](LICENSE). Data, results and text are under [CC BY 4.0](LICENSES/CC-BY-4.0.txt). Third-party models and tools keep [their own licences](LICENSING.md). This is research on synthetic data, not a medical device and not medical advice.
