# Agent instructions

Read [README.md](README.md) and [TASK.md](TASK.md) first. For anything about published results, also read the [protocol](experiments/EXP-001/PROTOCOL.md), the [results](experiments/EXP-001/RESULTS.md) and the relevant [decisions](docs/decisions/).

Then follow the [shared instructions](https://github.com/ondevice-med-ai/methodology/blob/main/AGENTS.md). This benchmark is in its **design stage**, so contributors may add only:

- a study: `uv run bench new-study <slug>`
- a synthetic case for the next dataset: `uv run bench new-case <slug> --dataset labsynth/v2`

Check a contribution with `uv run bench validate --changed`.

EXP-001 and LabSynth v1 were published before the shared [standard](https://github.com/ondevice-med-ai/methodology/blob/main/BENCHMARK_STANDARD.md). They are an archive with their own format and their own `omai` command. Everything new follows the standard: do not add an EXP-002.

## Never change

- `datasets/labsynth/v1/`
- In `experiments/EXP-001/`: `PROTOCOL.md`, `configs/`, `prompts/`, `runs/`, `releases/` and `reports/`
- `src/omai/scoring/`, `src/omai/synth/catalog.py` and `src/omai/ocr.py`: the published results record their digest. Put new analysis code elsewhere.
- Decisions in `docs/decisions/`. A new decision gets a new file.

A correction or a new result gets a new version or a new folder. Do not repair a prediction, and do not hide a failed run.

## Rules

- Only the scorer reads the answers (`gt/`). Never show them to a model, a rule or a routing step, and never tune on the holdout.
- LabSynth v1 answers are public: call new results on it retrospective, not blind.
- Compare only results with the same form of input. State how many rows and reports a number refers to.
- Synthetic data only. No patient documents, personal data, secrets, model weights or paths from a personal computer.
- Models run locally. Ask before large downloads or long runs.
- Never present results as clinical validation or medical advice.

## Check your work

```bash
uv run ruff check src tests experiments
uv run bench validate
uv run pytest
uv run omai synth-verify --config datasets/labsynth/v1/config.json   # after changes to the generator
```

Report the commands you ran and any that failed.
