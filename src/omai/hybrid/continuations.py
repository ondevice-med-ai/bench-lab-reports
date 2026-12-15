"""Conservative association of numeric reference intervals on continuation lines."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from itertools import pairwise
from statistics import median

from ..geo.types import GeoDocument, GeoLine
from . import spans, vocab
from .checks import check_row
from .types import CandidateRow

POLICY_ID = "wrapped-ranges-1"


@dataclass
class _Continuation:
    index: int
    original: CandidateRow
    repaired: CandidateRow
    line: GeoLine
    height: float
    gap: float


def _match(doc, anchor, line, next_anchor, row, structural, historical, index):
    if (anchor.page != line.page or line.line_id in structural or line.line_id in historical
            or row.reference_range or not row.analyte or not any(c.isalpha() for c in row.analyte)
            or not row.value
            or not any(c.isdigit() for c in row.value) or not vocab.is_valid_value(row.value)):
        return None
    if not any(c.isdigit() for c in line.text) or not vocab.is_valid_range(line.text):
        return None
    height = median(w.y1 - w.y0 for w in anchor.words)
    gap = line.y - anchor.y
    if height <= 0 or not 0 < gap <= 2.5 * height:
        return None
    if next_anchor and next_anchor.page == line.page and next_anchor.y - line.y < gap - height / 3:
        return None

    # Recover the printed positions of the measurement fields, even when a flag sits to their right.
    toks = spans.tokens_of(doc, row.line_ids)
    runs = spans.assign(row.fields(), toks)
    if runs is None:
        return None
    end = max(runs[f][1] for f in ("value", "unit") if f in runs)
    if line.words[0].x0 < toks[end - 1].x1 + height:
        return None

    repaired = replace(row, reference_range=line.text, line_ids=[*row.line_ids, line.line_id],
                       mapping_notes=[*row.mapping_notes, POLICY_ID])
    if check_row(repaired, doc):
        return None
    return _Continuation(index, row, repaired, line, height, gap)


def _same_pattern(a: _Continuation, b: _Continuation) -> bool:
    scale = min(a.height, b.height)
    return (a.line.page == b.line.page and a.original.panel == b.original.panel
            and abs(a.index - b.index) <= 8
            and abs(a.line.words[0].x0 - b.line.words[0].x0) <= scale
            and abs(a.gap - b.gap) <= scale / 2)


def attach_wrapped_ranges(doc: GeoDocument, rows: list[CandidateRow]) -> tuple[list[CandidateRow], list[dict]]:
    """Require a repeated local pattern and preserve source line ownership for downstream verification."""
    single = {r.line_ids[0]: r for r in rows if len(r.line_ids) == 1}
    multiple = {lid for r in rows if len(r.line_ids) > 1 for lid in r.line_ids}
    structural = multiple | {lid for r in doc.rows if r.row_type in {"header", "section_title"}
                             for lid in r.line_ids}
    historical = {lid for r in doc.rows if r.extra.get("historical") for lid in r.line_ids}
    possible = []
    for i, (anchor, line) in enumerate(pairwise(doc.lines)):
        row = single.get(anchor.line_id)
        if row is None:
            continue
        next_line = doc.lines[i + 2] if i + 2 < len(doc.lines) else None
        following = next_line if next_line and next_line.line_id in single else None
        item = _match(doc, anchor, line, following, row, structural, historical, i)
        if item is not None:
            possible.append(item)

    accepted = {item.original.row_id: item for item in possible
                if any(other is not item and _same_pattern(item, other) for other in possible)}
    # An ambiguous chain cannot own the same source line as both anchor and continuation.
    overlap = {item.original.line_ids[0] for item in accepted.values()} & {
        item.line.line_id for item in accepted.values()
    }
    accepted = {rid: item for rid, item in accepted.items()
                if item.original.line_ids[0] not in overlap and item.line.line_id not in overlap}
    consumed = {item.line.line_id for item in accepted.values()}
    adjusted = [accepted[r.row_id].repaired if r.row_id in accepted else r
                for r in rows if not consumed.intersection(r.line_ids)]
    trace = [{"row_id": item.original.row_id, "line_id": item.line.line_id} for item in accepted.values()]
    return adjusted, trace


_DATE_AT_END = re.compile(r"(?:^|\s)(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}[/.-][0-9]{1,2}[/.-][0-9]{4})$")
_CLOCK = re.compile(r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?$")
PREFACE_TIMESTAMP = "preface_timestamp"


def preface_timestamps(doc: GeoDocument, rows: list[CandidateRow]) -> set[str]:
    """Recognize date and clock pairs misread as results above a known first-page table header."""
    preface = set()
    for r in doc.rows:
        if not r.line_ids or not r.line_ids[0].startswith("p1-"):
            return set()
        if r.row_type == "header":
            return {row.row_id for row in rows
                    if len(row.line_ids) == 1 and row.line_ids[0] in preface
                    and not row.unit and not row.reference_range
                    and _DATE_AT_END.search(row.analyte or "") and _CLOCK.fullmatch(row.value or "")}
        preface.update(r.line_ids)
    return set()

