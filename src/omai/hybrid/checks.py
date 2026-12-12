"""``checks-1``: deterministic signals on the first extraction (always run).

Each signal is computed from the candidate row and the printed text lines it came from. No ground truth,
analyte catalogue or clinical plausibility is used; an unusual printed value is never a signal by itself.
See ``experiments/EXP-001/D-DESIGN.md`` section 3 [3] for the table of signals and the error classes they target.
"""

from __future__ import annotations

import re
from collections import Counter

from ..geo.lexicon import fold
from ..geo.types import GeoDocument
from . import spans, vocab
from .types import (
    S1_FLAG_RESIDUE,
    S2_RANGE_UNPARSEABLE,
    S3_UNIT_INVALID,
    S4_VALUE_SHAPE,
    S5_UNCONSUMED_TOKENS,
    S6_NON_RESULT,
    S7_COVERAGE,
    S8_DUPLICATE_NAME,
    SD_DOCUMENT,
    CandidateRow,
    Signal,
)

CHECKS_ID = "checks-1"
DEFAULT_THETA = 0.5
_LONG_LINE_TOKENS = 14
_INDENT_PT = 20.0          # a line starting this far right of the row above is printed in the result columns
_IGNORABLE_TOKEN = re.compile(r"^(?:[:;|.,_=…·•]+|\[\d{1,2}\])$")


def _has_marker(tokens: list[str]) -> bool:
    if any(vocab.is_flag_token(t) for t in tokens):
        return True
    # position indicators: two or more consecutive tokens made of <, >, *
    run = 0
    for t in tokens:
        run = run + 1 if t in vocab.INDICATOR_CHARS else 0
        if run >= 2:
            return True
    return False


def _line_tokens(doc: GeoDocument, line_ids: list[str]) -> list[str]:
    toks: list[str] = []
    for lid in line_ids:
        ln = doc.line(lid)
        if ln is not None:
            toks.extend(w.text for w in ln.words)
    return toks


def unconsumed_tokens(row: CandidateRow, doc: GeoDocument) -> list[str] | None:
    """Tokens printed on the row's lines that no field of the row accounts for (each token used once, whole
    tokens only, see :mod:`spans`); tokens under a historical column and pure punctuation are not counted.
    None when the fields cannot be aligned to the printed tokens at all."""
    toks = spans.tokens_of(doc, row.line_ids)
    runs = spans.assign(row.fields(), toks)
    if runs is None:
        return None
    field_toks = {t for v in row.fields().values() if v for t in v.split()}
    # a pure symbol printed twice ("Neutrophils %  62.8  %") is accounted for by the field that prints it
    return [t.text for t in spans.leftover(toks, runs)
            if not _IGNORABLE_TOKEN.match(t.text)
            and not (t.text in field_toks and not any(ch.isalnum() for ch in t.text))]


_MAX_VALUE_TOKENS = 4
_SENTENCE_TOKENS = 5       # a line of 5+ tokens ending with a full stop is running text
#: S6 reasons strong enough to let merge-1 accept a drop (the others only ask for review)
STRONG_NON_RESULT = frozenset({"non_result_cue", "long_text", "sentence"})


def check_row(row: CandidateRow, doc: GeoDocument) -> list[Signal]:
    """Signals S1-S6 of one row (the ones that depend only on the row and its own lines)."""
    sig: list[Signal] = []

    def add(code: str, detail: str) -> None:
        sig.append(Signal(code=code, row_id=row.row_id, detail=detail, line_ids=list(row.line_ids)))

    rng = (row.reference_range or "").strip()
    unit = (row.unit or "").strip()
    value = (row.value or "").strip()
    # S1: a marker still sits in the range, unit or value
    residue = []
    if rng and _has_marker(rng.split()):
        residue.append("range")
    if unit and len(unit.split()) > 1 and _has_marker(unit.split()):
        residue.append("unit")
    if value and len(value.split()) > 1 and _has_marker(value.split()[1:]):
        residue.append("value")
    if unit and len(unit.split()) == 1 and fold(unit) != "l" and vocab.is_flag_text(unit):
        residue.append("unit_is_flag")        # "L" alone is also litre, so it is not taken as a flag here
    if rng and len(rng.split()) > 1 and fold(rng.split()[0]) in vocab.ABNORMAL_CODES \
            and vocab.is_valid_range(" ".join(rng.split()[1:])):
        residue.append("range_abnormal_code")
    if row.flag and row.flag.strip() and not vocab.is_flag_text(row.flag):
        residue.append("flag_shape")          # the flag field holds something that is not a printed marker
    if residue:
        add(S1_FLAG_RESIDUE, "+".join(residue))
    # S2: range grammar
    if rng and not vocab.is_valid_range(rng):
        add(S2_RANGE_UNPARSEABLE, "range_grammar")
    # S3: unit grammar
    if unit:
        probs = vocab.unit_problems(unit)
        if probs:
            add(S3_UNIT_INVALID, "+".join(sorted(set(probs))))
    # S4: value shape
    if not value:
        add(S4_VALUE_SHAPE, "empty_value")
    elif vocab.looks_like_unit(value):
        add(S4_VALUE_SHAPE, "value_looks_like_unit")
    elif fold(value) in vocab.RANGE_WORDS and not vocab.is_number(value):
        add(S4_VALUE_SHAPE, "value_is_connector")
    elif not vocab.is_valid_value(value) and vocab.has_qualitative_word(unit):
        add(S4_VALUE_SHAPE, "qualitative_value_split")
    elif len(value.split()) > _MAX_VALUE_TOKENS and not vocab.is_qualitative(value):
        add(S4_VALUE_SHAPE, "value_is_text")
    elif vocab.qualitative_split(value, unit or rng):
        add(S4_VALUE_SHAPE, "qualitative_phrase_split")
    # S5: printed tokens not accounted for
    left = unconsumed_tokens(row, doc)
    if left is None:
        add(S5_UNCONSUMED_TOKENS, "fields_not_aligned")
    elif left:
        add(S5_UNCONSUMED_TOKENS, f"n={len(left)}")
    # S6: not a result row
    line_toks = _line_tokens(doc, row.line_ids)
    words = {fold(t).strip(".,;:()") for t in line_toks}
    reasons = []
    if value and not any(ch.isdigit() for ch in value) and not vocab.is_valid_value(value):
        reasons.append("value_not_result_like")
    if len(line_toks) > _LONG_LINE_TOKENS or len((row.analyte or "").split()) > 6:
        reasons.append("long_text")
    if (row.analyte or "").rstrip().endswith(":"):
        reasons.append("label")
    if words & vocab.NON_RESULT_CUES:
        reasons.append("non_result_cue")
    if len(line_toks) >= _SENTENCE_TOKENS and line_toks[-1].endswith(".") and not vocab.is_number(line_toks[-1]):
        reasons.append("sentence")
    if reasons:
        add(S6_NON_RESULT, "+".join(reasons))
    return sig


def _name_key(name: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w%#]+", " ", fold(name or ""))).strip()


def run_checks(doc: GeoDocument, rows: list[CandidateRow], theta: float = DEFAULT_THETA
               ) -> tuple[dict[str, list[Signal]], list[Signal]]:
    """Row signals by row id, plus extra signals (uncovered lines, document level)."""
    row_sig: dict[str, list[Signal]] = {r.row_id: check_row(r, doc) for r in rows}
    extra: list[Signal] = []

    # S8: duplicated analyte name inside one panel
    keys = Counter((r.panel, _name_key(r.analyte)) for r in rows)
    for r in rows:
        if keys[(r.panel, _name_key(r.analyte))] > 1:
            row_sig[r.row_id].append(Signal(S8_DUPLICATE_NAME, r.row_id, "same_name_same_panel", list(r.line_ids)))

    # S7: coverage of the table region
    pos = {ln.line_id: i for i, ln in enumerate(doc.lines)}
    covered = {lid for r in rows for lid in r.line_ids}
    structural = {lid for gr in doc.rows if gr.row_type in ("header", "section_title") for lid in gr.line_ids}
    row_of_line = {lid: r.row_id for r in rows for lid in r.line_ids}
    by_page: dict[int, list[int]] = {}
    for r in rows:
        for lid in r.line_ids:
            ln = doc.line(lid)
            if ln is not None:
                by_page.setdefault(ln.page, []).append(pos[lid])
    for page, idxs in by_page.items():
        lo, hi = min(idxs), max(idxs)
        if hi + 1 < len(doc.lines) and doc.lines[hi + 1].page == page:
            hi += 1                      # a wrapped continuation right below the last row of the page
        for i in range(lo, hi + 1):
            ln = doc.lines[i]
            if ln.page != page or ln.line_id in covered or ln.line_id in structural:
                continue
            content = any(ch.isdigit() for ch in ln.text) or vocab.has_qualitative_word(ln.text)
            prev = doc.lines[i - 1] if i > 0 else None
            above = row_of_line.get(prev.line_id) if prev is not None and prev.page == page else None
            indented = False
            if above is not None and prev.words and ln.words:
                indented = ln.words[0].x0 > prev.words[0].x0 + _INDENT_PT
            label = bool(ln.words) and ln.words[0].text.endswith(":")       # "Comment: ...", "Note: ..."
            cue = bool({fold(w.text).strip(".,;:()") for w in ln.words} & vocab.NON_RESULT_CUES)
            if label or (i > max(idxs) and (cue or not indented)):
                continue
            if above is not None and (content or indented):
                # a continuation right below a row (wrapped range or value printed in the result columns)
                row_sig[above].append(Signal(S7_COVERAGE, above, "continuation_line", [ln.line_id]))
            elif content and i <= max(idxs):      # below the last row only continuations count
                extra.append(Signal(S7_COVERAGE, None, "uncovered_line", [ln.line_id]))

    # SD: document level
    flagged = sum(1 for r in rows if row_sig[r.row_id])
    has_text = any(ln.text.strip() for ln in doc.lines)
    pages_with_rows = {doc.line(lid).page for r in rows for lid in r.line_ids if doc.line(lid) is not None}
    missing = [p for p in sorted({ln.page for ln in doc.lines})
               if p not in pages_with_rows and _result_like_lines(doc, p) >= _MIN_RESULT_LINES]
    if not rows and has_text:
        extra.append(Signal(SD_DOCUMENT, None, "no_rows_on_text_layer"))
    elif missing:
        extra.append(Signal(SD_DOCUMENT, None, "page_without_rows:" + ",".join(f"p{p}" for p in missing)))
    elif rows and flagged / len(rows) > theta:
        extra.append(Signal(SD_DOCUMENT, None, f"flagged_share={flagged / len(rows):.2f}"))
    return row_sig, extra


_MIN_RESULT_LINES = 3


def _result_like_lines(doc: GeoDocument, page: int) -> int:
    """Lines of a page that look like result rows: a name, then a value-shaped token, no footer vocabulary."""
    n = 0
    for ln in doc.lines:
        if ln.page != page or len(ln.words) < 2:
            continue
        toks = [w.text for w in ln.words]
        if {fold(t).strip(".,;:()") for t in toks} & vocab.NON_RESULT_CUES:
            continue
        if any(ch.isalpha() for ch in toks[0]) and any(vocab.is_valid_value(t) for t in toks[1:]):
            n += 1
    return n


def score_signals(signals: list[Signal]) -> int:
    return len({s.code for s in signals})
