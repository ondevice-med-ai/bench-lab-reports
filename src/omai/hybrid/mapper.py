"""``geo-map-1``: contract mapping of the reader rows to extraction-1 rows.

Copies the printed fields and fills the one field the reader does not produce, ``flag``: a standalone abnormal-
value marker adjacent to the value (last token of the value, first or last token(s) of the range, first token of a
multi-token unit, or a single-letter abnormal code such as ``A`` at the start of the range) is moved to ``flag`` as
printed. A ``<``/``>`` directly followed by a number is a comparator and is never moved. One column shift is undone:
when the unit cell is empty or holds only a flag token and the range cell starts with a unit-shaped token followed
by a valid range, that token is the unit (flag column printed between value and unit). ``panel`` is the nearest
preceding section title. Tokens the reader placed under a historical column are carried as ``ignored_tokens``.
Nothing else is corrected: the remaining defects are left to the checks (checks-1).
"""

from __future__ import annotations

from ..geo.lexicon import fold
from ..geo.types import GeoDocument
from . import vocab
from .types import CandidateRow

MAPPER_ID = "geo-map-1"


def _leading_marker(tokens: list[str]) -> tuple[str | None, list[str]]:
    """Marker at the start of a token list (a flag symbol/word or a position indicator of <, >, *)."""
    k = 0
    while k < len(tokens) and tokens[k] in vocab.INDICATOR_CHARS:
        k += 1
    # A trailing "<" or ">" of the prefix followed by a number is the range comparator, not part of the marker.
    if 0 < k < len(tokens) and tokens[k - 1] in ("<", ">") and vocab.is_number(tokens[k]):
        k -= 1
    if k >= 2:
        return " ".join(tokens[:k]), tokens[k:]
    if k == 1 and tokens[0] == "*":
        return "*", tokens[1:]
    if tokens and tokens[0] not in vocab.INDICATOR_CHARS and len(tokens) > 1 \
            and fold(tokens[0]) not in vocab.ABNORMAL_CODES \
            and (vocab.is_flag_token(tokens[0]) or vocab.is_flag_text(tokens[0])):
        return tokens[0], tokens[1:]
    return None, tokens


def _trailing_marker(tokens: list[str]) -> tuple[str | None, list[str]]:
    k = len(tokens)
    while k > 0 and tokens[k - 1] in vocab.INDICATOR_CHARS:
        k -= 1
    if len(tokens) - k >= 2 or (len(tokens) - k == 1 and tokens[-1] == "*"):
        return " ".join(tokens[k:]), tokens[:k]
    if len(tokens) > 1 and tokens[-1] not in vocab.INDICATOR_CHARS \
            and fold(tokens[-1]) not in vocab.ABNORMAL_CODES \
            and (vocab.is_flag_token(tokens[-1]) or vocab.is_flag_text(tokens[-1])):
        return tokens[-1], tokens[:-1]
    return None, tokens


def _join(tokens: list[str]) -> str | None:
    return " ".join(tokens) if tokens else None


def map_row(analyte: str | None, value: str | None, unit: str | None, rng: str | None
            ) -> tuple[dict, list[str]]:
    """Return extraction-1 fields and mapping notes for one reader row."""
    notes: list[str] = []
    flag = None
    v = (value or "").split()
    # value: "9.4 ↑" (a symbol after the value token)
    if len(v) > 1 and (vocab.is_flag_token(v[-1]) or v[-1] in ("<", ">", "≤", "≥")):
        flag, v = v[-1], v[:-1]
        notes.append("flag_from_value")
    r = (rng or "").split()
    if r and flag is None:
        f, rest = _leading_marker(r)
        if f is not None:
            flag, r = f, rest
            notes.append("flag_from_range_prefix")
        else:
            f2, rest2 = _trailing_marker(r)
            if f2 is not None:
                flag, r = f2, rest2
                notes.append("flag_from_range_suffix")
    u = (unit or "").split()
    # column shift: flag (or nothing) in the unit cell, unit at the start of the range cell
    if len(r) >= 2 and len(u) <= 1 and vocab.looks_like_unit(r[0]) and vocab.is_valid_range(" ".join(r[1:])):
        if not u or (flag is None and vocab.is_flag_text(u[0])):
            if u:
                flag = u[0]
                notes.append("flag_from_unit_cell")
            u, r = [r[0]], r[1:]
            notes.append("unit_from_range_prefix")
    # single-letter abnormal code at the start of the range ("A Negative")
    if len(r) >= 2 and flag is None and vocab.fold(r[0]) in vocab.ABNORMAL_CODES \
            and vocab.is_valid_range(" ".join(r[1:])):
        flag, r = r[0], r[1:]
        notes.append("flag_from_range_prefix")
    if len(u) > 1 and flag is None:
        f3, rest3 = _leading_marker(u)
        if f3 is not None:
            flag, u = f3, rest3
            notes.append("flag_from_unit_prefix")
    fields = {"analyte": analyte, "value": _join(v), "unit": _join(u), "reference_range": _join(r), "flag": flag}
    return fields, notes


def map_document(doc: GeoDocument) -> list[CandidateRow]:
    panel = None
    out: list[CandidateRow] = []
    for row in doc.rows:
        if row.row_type == "section_title" and row.analyte:
            panel = row.analyte
            continue
        if not row.emitted:
            continue
        fields, notes = map_row(row.analyte, row.value, row.unit, row.reference_range)
        out.append(CandidateRow(row_id=row.row_id, panel=panel, comment=None, line_ids=list(row.line_ids),
                                mapping_notes=notes, ignored_tokens=list(row.extra.get("historical") or []),
                                **fields))
    return out


def to_result(row: CandidateRow) -> dict:
    """extraction-1 result object."""
    return {"panel": row.panel, "analyte": row.analyte or "", "value": row.value, "unit": row.unit,
            "reference_range": row.reference_range, "flag": row.flag, "comment": row.comment}
