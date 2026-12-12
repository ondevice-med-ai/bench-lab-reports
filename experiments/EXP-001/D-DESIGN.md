# EXP-001 D - hybrid pipeline design (draft, not frozen)

Status: design and implementation draft for the hybrid family D (rules first, a local LLM only where needed).
Nothing here is a result. Native PDFs only (the reader needs a text layer); images and scans are out of scope
for D-1 and stay a declared limitation.

## 1. Question

On native PDF laboratory reports, does a deterministic geometric reader plus deterministic checks plus a small
local LLM (Gemma 4 E2B) used as a *reviewer* improve on the reader alone, and is it enough to call the LLM only
where the checks find a problem (**D-on-demand**) or is it worth calling it on every document (**D-always**)?

## 2. Pipeline

```
PDF -> [0] ingest -> [1] geo-reader-1 -> [2] geo-map-1 -> [3] checks-1 (always)
                                                              |
                                          [4] route-1 <-------+
          no signal: keep                row signals: targeted request    SD: whole-document request
                                                (D-always: whole-document request on every document)
                                          [5] refine-1 (Gemma 4 E2B, constrained JSON, edits only)
                                          [6] merge-1 (deterministic)
                                          [7] extraction-1 output + D trace
```

Configurations (same reader, mapper, checks, model, prompt and merge; only the routing scope changes):

| id | routing | LLM |
|---|---|---|
| `C-geo` | none (stages 0-3 only, checks still recorded) | none |
| `D-geo-ondemand-gemma4-e2b` | `on_demand` | Gemma 4 E2B UD-Q4_K_XL, llama.cpp b12686 |
| `D-geo-always-gemma4-e2b` | `always` | same |

Reference arm (already implemented): `B-textlayer-gemma4-e2b` (LLM alone on the same text layer).

## 3. Stages and contracts

### [1] geo-reader-1 (`src/omai/geo/`, reader version 1.2.0)

Geometric reader of the native text layer: words with coordinates (pypdfium2) -> lines clustered by vertical
position -> column detection (value column by histogram, global prior across pages) -> per-row role assignment
(analyte, value, unit, range) and row type (analyte, header, section title, footer, noise).
Output: `GeoDocument` (`src/omai/geo/types.py`). Requirements:
- **Language-neutral.** Geometry and character classes first. Every word list (header words, historical-column
  header words, short semi-quantitative results) lives in `src/omai/geo/lexicon.py`, as multilingual data (at
  least English and Italian, plus other European languages where cheap), never inline in the algorithm. No rule
  may be specific to one dataset, one layout or one laboratory.
- Locale-neutral numbers: decimal point or comma, comparators (`< > <= >= ≤ ≥`), also glued to the value (`>90`).
- Deterministic; no model, no ground truth, no catalogue.
- Provenance: every row lists the line ids it was built from; every line keeps its words and a
  column-preserving `layout_text`.
- Dependencies: pypdfium2 only (already a core dependency). No AGPL dependency.

1.1.0 (dev calibration 2026-12-12, LabSynth v1 dev only):
- **Historical columns.** A table-header line with at least two header words and a historical header word
  (`Previous`, `Precedente`, `Vorwert`...) defines an x-band from the midpoint after the previous header word to
  the next header word. Value-shaped tokens under it are excluded from column detection and from every field,
  and kept on the row by position (`extra.historical`: text and x0). A band applies below its header until the
  next table header of any kind (a table header without a historical column ends it), and carries over to the
  next page of the same width only for the rows above that page's first table header. (1.2.0, after review.)
- **Section titles by geometry.** A short (<= 6 words), alphabetic, value-free line starting in the analyte
  column, beginning with a capital and printed at least 8 % taller than the median result row of the page is a
  section title whatever its case. An all-caps "title" printed more than 10 % smaller than the result rows is page
  metadata (patient/specimen boxes) and becomes noise. An all-caps analyte with a short result (`1+`, `NEG`) or a
  comparator value (`>90`) is a result row, not a title.

### [2] geo-map-1 (`src/omai/hybrid/mapper.py`)

Contract mapping, from the emitted reader rows to `extraction-1` rows (`CandidateRow`):
- `analyte`, `value`, `unit`, `reference_range` copied as printed.
- `flag`: the contract has a flag field, the reader has none. Standalone abnormal-value markers adjacent to the
  value are moved to `flag` when they are the first/last token of the range, the first token of the unit or the
  last token of the value: flag symbols and words of the lexicon (`H L HH LL * ** ↑ ↓ ⇑ ⇓ ▲ ▼ High Low...`, also
  wrapped as `L*`, `(H)`), graphical position indicators made only of `<`, `>` and `*` tokens (e.g. `< * >`),
  and the single-letter abnormal codes `A`/`AA` only as the first token of a range followed by a valid range.
  A `<`/`>` immediately followed by a number is a comparator, never a flag. The printed marker is kept as the flag.
- One column shift is undone: if the unit cell is empty or holds only a flag token and the range cell starts with
  a unit-shaped token followed by a valid range, that token is the unit (and the unit-cell token the flag).
- `panel`: text of the nearest preceding `section_title` row, else null. `comment`: null.
- Tokens under a historical column are carried as `ignored_tokens` (text and position) for the trace; span
  alignment identifies them by position and never assigns them to a field, nor counts them as unconsumed.
- Document fields: null (not attempted by C-geo). `notes`, `inconsistencies`: empty lists.
- Every move is recorded in `mapping_notes`. Nothing else is corrected (the other classes become signals).

### [3] checks-1 (`src/omai/hybrid/checks.py`, `vocab.py`, `spans.py`), always run

Row-level signals (codes in `src/omai/hybrid/types.py`). Each signal is computed from the candidate row and the
text lines it came from; none uses ground truth, a catalogue of analytes or clinical plausibility.

**Token-span alignment** (`spans.py`, shared with merge-1): a field is printed on a set of lines when it equals a
run of whole consecutive tokens (joined by single spaces, or glued without spaces only between tokens of the same
line separated by at most 8 pt, i.e. inside one printed cell). Runs follow reading order and cross a line boundary
only between consecutive lines of a page, and never include a token under a historical column.
The fields of a row get non-overlapping runs (each printed token used once), with the analyte before the value
and the value before the reference range. A substring of a token never counts.

| code | condition | error classes |
|---|---|---|
| S1 flag residue | range/unit/value still contain marker tokens or position indicators; the unit is a lone flag token other than `L`; the range starts with `A`/`AA` and a valid range; or the flag field is not a printed marker (`flag_shape`; a lone comparator is not a flag) | 1, 9 |
| S2 range unparseable | range not empty and not in the range grammar: `a - b`, `a-b`, `< a`, `> a`, `<= a`, `≥ a`, worded two-bound forms starting with a "from" word (`from a to b`, `da a a b`), worded one-sided forms with a one-sided word (`fino a 40`, `less than 5`), a qualitative term or `term/term`. A worded range must end with a bound (`135 to`, `from 135` are truncated) | 2, 6, 7 |
| S3 unit invalid | unit not empty and not in the unit grammar (symbols, `/`, `^`, `x10^n`, `%`, short unit words of the lexicon), or containing qualitative terms / connector words | 2, 3, 8 |
| S4 value shape | value empty, looks like a unit, is a connector word, is a sentence (> 4 tokens, not qualitative), or a qualitative phrase is split across cells (value ending with a modifier such as `Dark`/`Not` and the next cell starting with a qualitative word, or a qualitative value followed by a post-modifier such as `scuro`) | 5, 8, 10 |
| S5 unconsumed tokens | tokens of the row's lines left over by the span alignment (whole tokens, multiplicity counted), except pure punctuation, historical-column tokens and a pure symbol that a field also prints (`Neutrophils % 62.8 %`); or the fields cannot be aligned at all (`fields_not_aligned`) | 4, 7, 8, 9 |
| S6 non-result row | value with no digit and not result-like, long text (> 14 tokens or > 6 analyte words), label ending with `:`, footer/legal vocabulary, or a sentence (>= 5 tokens ending with a full stop). `non_result_cue`, `long_text` and `sentence` are *strong* reasons | 5, 11 |
| S7 coverage | a text line between the first and last emitted row of a page with a number or qualitative term that no row covers; or a continuation right below a row (content, or indented), including the line right below the last row of a page when it is indented and has no footer vocabulary. Lines starting with a label (`Comment:`, `Note:`) are row comments, not continuations | 6, 10, 11 |
| S8 duplicate name | the same normalised analyte name twice in the same panel | 4 |

Document-level signal **SD**: share of emitted rows with at least one row signal > θ (θ = 0.5, fixed in
advance, sensitivity reported); zero emitted rows on a document with text; or a page without emitted rows that
has at least 3 result-like lines (a name followed by a value-shaped token, no footer vocabulary).

Error taxonomy (observed on real reports by the owner, ordered by frequency): 1 flag not separated;
2 "from X to Y" ranges split across columns; 3 qualitative range taken as unit; 4 analyte names altered
(suffix such as `%` dropped, punctuation dropped, service prefixes); 5 non-result text extracted as rows;
6 multi-line ranges truncated; 7 adjacent columns glued to the range; 8 multi-word text values split;
9 comparators lost or moved; 10 value on a slightly different text line; 11 rows lost (labels ending with `:`,
wrapped names).

### [4] route-1 (`src/omai/hybrid/route.py`)

- `none`: no request.
- `on_demand`: no signal -> no request. Row signals only -> one targeted request per document with the
  flagged rows (editable), their source lines and the evidence lines of their signals (S7: the uncovered line)
  and the uncovered S7 lines without a row, each with 2 neighbouring lines on each side (same document order,
  pages may be crossed). SD -> one whole-document request (all rows, all lines).
- `always`: one whole-document request per document.
- A document without text lines gets no request in any mode.
The routing decision and its reasons are recorded per document.

### [5] refine-1 (`src/omai/hybrid/refine.py`, prompt `experiments/EXP-001/prompts/refine-v2.md`)

Input: the shown source lines as `line_id [owner] | layout_text`, where owner is the row id built from the line,
`no row` or `title/header`; then one JSON object per row printed on the shown lines (`row_id`, `editable`, the
five fields with explicit nulls, `lines`, `checks`). Unflagged rows are shown as context (`editable: false`).
Task: transcribe exactly as printed; return only edits; never correct, normalise or interpret values; never
invent rows; cite the source lines of every edit. A minimal format example is part of the prompt.
Output contract `d-delta-1` (`src/omai/schemas/d-delta-1.schema.json`), constrained decoding (`json_schema`):

```json
{"edits": [{"action": "replace|drop|add", "row_id": "r12 or null", "evidence_line_ids": ["p1-l14"],
            "analyte": "...", "value": "...", "unit": "...", "reference_range": "...", "flag": "..."}]}
```

Parsing: `json.loads` with duplicate keys refused, then schema validation; no repair. Decoding: temperature 0,
seed 42, `max_tokens` 4096, same model files, runtime and server profile as `B-textlayer-gemma4-e2b`. Only an
answer with `finish_reason == "stop"` is used. An empty edit list means "keep everything".

### [6] merge-1 (`src/omai/hybrid/merge.py`), deterministic

1. Refiner failure of any kind (HTTP error, timeout, dead server, truncation, invalid or ambiguous JSON) ->
   first extraction kept, signals stay open (`unresolved`). Failures are counted per run.
2. **Payload:** citations must be unique and non-empty; `replace`/`drop` name a row, `add` names none; `drop`
   carries null fields. **Scope:** `replace`/`drop` only on rows shown as editable; every cited line must have
   been shown.
3. **Evidence:** every non-null field must be printed on the cited lines (token-span alignment of [3]), and all
   fields together on consecutive lines of one page (one table row, possibly wrapped). Cited lines of a `replace`
   are the row's own lines (at least one of them printing a field) or lines owned by no row and not claimed by
   another applied edit, each extra line printing part of a field; header/section-title lines and lines of other
   rows are refused. Output fields of repaired and added rows are the printed tokens (single-spaced), not the
   refiner's strings.
4. `replace` on a row with signals: applied if the evidence holds, the analyte is not empty and checks-1 finds no
   signal left on the repaired row in the final document (S1-S6 recomputed, S7 while the continuation is part of
   no output row, S8 against the other output rows); otherwise the row stays `unresolved` with the refiner's
   printed reading stored as `alternative`. Status `repaired`. **Fixed point:** an edit that fails in the final
   document is withdrawn and the whole merge recomputed without it (its claimed lines released), until every
   applied edit holds in the same final document; this terminates because each round withdraws at least one edit.
5. `replace` on a row without signals: never applied. With valid evidence the row becomes `conflict` (reading
   stored as `alternative`); without, the row stays `kept` and the rejected edit is recorded.
6. Two or more edits on the same row: none is applied (`unresolved` if flagged, `conflict` otherwise).
7. `drop`: admissible only on rows with S6 and either a strong S6 reason or an invalid value, citing the row's own
   lines. It removes the row (`dropped`, absent from the output; the trace keeps it) only if the row's lines print
   no result-like token (no number, no qualitative result); otherwise the row stays in the output, `unresolved`,
   with the drop proposal as `alternative` (a person decides). A silent drop can therefore only remove a line
   that prints no result at all.
8. `add`: only on lines owned by no row (not dropped rows, not headers), every cited line printing part of the
   new row, with analyte and value, and not duplicating the name of another output row of its panel; panel =
   nearest section title above the line of its value. Status `added`, **always marked for review**.
9. Rows with signals and no accepted edit: `unresolved`. Rows without signals and no edit: `kept`.
`needs_review` = `conflict`, `unresolved` or `added`. The LLM never changes the output silently, except an
accepted repair of a flagged row whose final reading passes every check, and the drop of a flagged non-result row
whose lines print no result-like token. Output order: original rows keep the printed order of their original
lines; an added row is placed by the line of its value.

### [7] Output, trace and runner

`predictions/<doc>__pdf.json` in the runner format (`status`, `output` = extraction-1, timings, refiner
failure flag, D-trace digest), scored by the unchanged scorer 1.0 when the dataset has references (a scoring
error stops the run; datasets without references record `scoring: skipped`). The D trace
(`d_trace/<doc>__pdf.json`) holds the reader diagnostics, candidate rows, signals, routing decision, refiner
status and edits, rejected edits and one `RowOutcome` per row (dropped rows included, flagged `in_output`).
Raw refiner responses are persisted under `responses/` before parsing. Every planned job ends with exactly one
prediction record (`ok`, `error` or `not_run`). Input PDFs are hashed against the manifest when the run is
planned and again when each file is read. Private reports (`external` split) must be written outside the
repository.

## 4. Evaluation

Sets:
- **LabSynth v1 dev** (development: checks, thresholds, prompt). The four LabSynth layouts were never used to
  develop the geometric reader.
- **LabSynth fresh test set** (`datasets/labsynth/v1-fresh`): new contents generated with the unchanged
  labsynth-1 generator and a new master seed, same four layouts, never seen before the D components are locked.
- **Real reports (private)**: pseudonymised Italian reports with a hand-verified reference transcription; only
  aggregate figures are reported, no content. Retrospective: the error taxonomy above was observed on real
  reports, so this set is not blind for the checks.

Lock: before the first run on the fresh test set and on real reports, `omai d-lock` writes (once, exclusive
creation, outside the locked patterns) the sha256 of every file that can change a D result or its evaluation
(reader, hybrid stages, schemas, scorer, runner, CLI and runtime client, every hybrid configuration with the
model, runtime and prompt files it names, this design, `d_analysis.py`, the dev and fresh dataset manifests,
`pyproject.toml`, `uv.lock`) and the digest of the verified file manifest of each installed runtime, to
`experiments/EXP-001/locks/`. The lock is committed before the first evaluation run: the commit is its
prepublication. `omai d-run` refuses the `fresh` and `external` splits without a lock, when any locked file or
the installed runtime differs, and refuses partial runs there; `dev` and `fresh` are read only from their
registered datasets, `external` only from a dataset outside the repository. Nothing is changed afterwards.
`d_analysis.py` refuses arms with different job lists, dataset manifests or (on locked splits) locks, verifies
every reference file against the dataset manifest, requires every D trace to match the digest recorded with its
prediction and in `run.json`, refuses the decision when an arm has jobs not ok, and applies the decision rule
below (`--decide`).

Metrics (per configuration, strict end-to-end, coherent documents):
- `record_correct` rate (headline, scorer 1.0) with content-cluster bootstrap interval; critical errors.
- **Silent errors**: output rows that are wrong (not `record_correct`, or fabricated) and not marked
  `needs_review`, per 100 ground-truth rows; plus omitted rows (silent by definition).
- **Review burden**: rows marked `needs_review` per report, and how many of them were actually wrong.
- Recoveries and regressions versus C-geo, row by row.
- Cost: share of documents with a request, requests and output tokens per report, seconds per report
  (reader, checks, LLM), peak VRAM and RSS, model load time.

Decision rule (fixed before the fresh-set run): choose **D-always** only if, versus D-on-demand, it reduces
silent errors by at least 0.5 per 100 rows and by at least 25 % relative, without more critical errors and
with at most twice the review burden. Otherwise choose **D-on-demand**.
