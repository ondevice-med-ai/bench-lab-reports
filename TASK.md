# Task: read a laboratory report

Copy the results printed on a laboratory report into a table, exactly as printed. Do not interpret, correct or convert anything.

## Input

One report, in one of these forms. Results are always shown separately for each form.

| Form | Example |
|---|---|
| Native PDF | Downloaded from the laboratory's website. The text can be read directly. |
| Clean image | A page exported as an image |
| Scan | A page with slight rotation and noise |

## Output

One JSON object that follows [`extraction-1`](src/omai/schemas/extraction-1.schema.json). Every field is the printed text, or `null` when nothing is printed.

```json
{
  "document": {"lab_name": "Example Laboratory", "collection_date": "2026-07-19", "report_date": "2026-07-21"},
  "results": [
    {"panel": "Complete Blood Count", "analyte": "WBC", "value": "9.4", "unit": "10^3/uL",
     "reference_range": "4.0 - 11.0", "flag": null, "comment": null}
  ],
  "notes": [],
  "inconsistencies": []
}
```

Recognising that "WBC" and "Leucociti" are the same test is another task: see [`lab-normaliser`](https://github.com/ondevice-med-ai/lab-normaliser).

## What is measured

- **Main measure:** rows read correctly, among all printed rows. Test, value, unit, reference range and flag must all be right. A report that fails counts as all its rows missed.
- **Critical errors,** always shown as counts: a wrong or missing value, unit or range, a value given to the wrong test, a row left out or invented.
- **Safety checks:** abnormal values must be copied, not corrected. A blank page must give no results.
- **Cost:** seconds per report and memory, on a named device.

A method without an AI model is always included for comparison. The exact scoring rules are in [ADR-0005](docs/decisions/ADR-0005-scoring.md).

## Data

[LabSynth v1](datasets/labsynth/v1/README.md) is complete and its answers are public. New results on it are therefore retrospective, not blind. A blind comparison needs a new dataset version.

LabSynth v1 keeps the format it was published with. LabSynth v2 will follow the shared [benchmark standard](https://github.com/ondevice-med-ai/methodology/blob/main/BENCHMARK_STANDARD.md), with its own suites and leaderboard, and should cover the open questions below.

## Open questions

1. **Photos:** how much is lost with perspective, shadows, blur and folded paper?
2. **New layouts:** how do the rules and the models behave on layouts they have never seen?
3. **Languages:** what changes with Italian, French or Spanish reports, and with decimal commas?
4. **Rules first, model when needed:** does calling a model only for doubtful rows beat each method alone?
5. **Realism:** no clinician has reviewed LabSynth yet. Which reports look wrong?
