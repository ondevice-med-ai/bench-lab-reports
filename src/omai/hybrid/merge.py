"""``merge-1``: deterministic merge of refiner edits into the first extraction (D-DESIGN.md section 3 [6]).

The refiner never changes the output silently:
* a repair is applied only to a row that checks-1 flagged, only if every field is a run of whole printed tokens
  on the cited lines (:mod:`spans`), all fields lie on consecutive lines of one page that include a line of the row,
  every cited line prints part of a field, the cited lines were shown to the refiner and belong to the row (or to no
  row), and checks-1 finds no signal left on any repaired row in the final document (fixed point: a repair that
  fails is withdrawn, its lines are released and the merge is recomputed without it);
* a different reading of an unflagged row is kept next to the original as a ``conflict`` for review;
* a drop removes a row only if it has a strong non-result signal and its lines print no result-like token
  (no number, no qualitative result); any other admissible drop is kept as a reviewable proposal;
* an added row is always marked for review and may not duplicate the name of another output row of its panel;
* everything else leaves the row as it was, ``unresolved`` if it had signals.
Output fields of repaired and added rows are the printed tokens (single-spaced), not the refiner's strings. Output
rows keep the printed order of their original lines; an added row is placed by the line of its value.
"""

from __future__ import annotations

from dataclasses import asdict, replace

from ..geo.types import GeoDocument
from . import spans, vocab
from .checks import STRONG_NON_RESULT, _name_key, check_row
from .types import (
    FIELDS,
    S6_NON_RESULT,
    S7_COVERAGE,
    S8_DUPLICATE_NAME,
    CandidateRow,
    Edit,
    RowOutcome,
    Signal,
)

MERGE_ID = "merge-1"
STRUCTURAL = "#structural"


def _clean(v) -> str | None:
    if v is None:
        return None
    v = " ".join(str(v).split())
    return v or None


def line_owners(doc: GeoDocument, rows: list[CandidateRow]) -> dict[str, str]:
    """line id -> candidate row id, or STRUCTURAL for header/section-title lines of the reader."""
    owner = {lid: STRUCTURAL for gr in doc.rows if gr.row_type in ("header", "section_title") for lid in gr.line_ids}
    for r in rows:
        for lid in r.line_ids:
            owner[lid] = r.row_id
    return owner


def validate_payload(e: Edit) -> str | None:
    if len(set(e.evidence_line_ids)) != len(e.evidence_line_ids):
        return "duplicate_citation"
    if not e.evidence_line_ids:
        return "no_evidence_lines"
    if e.action in ("replace", "drop") and not e.row_id:
        return "missing_row_id"
    if e.action == "add" and e.row_id is not None:
        return "row_id_on_add"
    if e.action == "drop" and any(_clean(e.fields.get(f)) for f in FIELDS):
        return "fields_on_drop"
    if e.action not in ("replace", "drop", "add"):
        return "unknown_action"
    return None


def evidence(e: Edit, doc: GeoDocument, shown: set[str] | None, owner: dict[str, str], row: CandidateRow | None,
             claimed: set[str]) -> tuple[str | None, dict | None, list[spans.Tok]]:
    """(rejection reason or None, field runs, tokens of the cited lines)."""
    if any(doc.line(lid) is None for lid in e.evidence_line_ids):
        return "unknown_evidence_line", None, []
    if shown is not None and any(lid not in shown for lid in e.evidence_line_ids):
        return "line_not_shown", None, []
    for lid in e.evidence_line_ids:
        o = owner.get(lid)
        if o == STRUCTURAL:
            return "structural_line", None, []
        if row is not None and o not in (None, row.row_id):
            return "foreign_line", None, []
        if row is None and o is not None:
            return "line_owned", None, []
        if o is None and lid in claimed:
            return "line_claimed", None, []
    if row is not None and not set(e.evidence_line_ids) & set(row.line_ids):
        return "evidence_outside_row", None, []
    toks = spans.tokens_of(doc, e.evidence_line_ids)
    if e.action == "drop":
        return None, {}, toks
    runs = spans.assign(e.fields, toks)
    if runs is None:
        return "field_not_printed", None, toks
    if not spans.one_block(toks, runs):
        return "fields_not_one_block", None, toks          # one table row: consecutive lines of one page
    used = set(spans.used_lines(toks, runs))
    if e.action == "add" and used != set(e.evidence_line_ids):
        return "padding_line", None, toks                  # every cited line must print part of the new row
    if row is not None:
        if not used & set(row.line_ids):
            return "fields_outside_row", None, toks
        if any(lid not in used for lid in e.evidence_line_ids if lid not in row.line_ids):
            return "padding_line", None, toks              # an extra line joins the row only if it prints a field
    return None, runs, toks


def _printed_fields(runs: dict, toks: list[spans.Tok]) -> dict:
    return {f: (spans.printed_text(toks, runs[f]) if f in runs else None) for f in FIELDS}


def _drop_allowed(row: CandidateRow, before: list[Signal]) -> bool:
    s6 = [s for s in before if s.code == S6_NON_RESULT]
    if not s6:
        return False
    reasons = {r for s in s6 for r in s.detail.split("+")}
    return bool(reasons & STRONG_NON_RESULT) or not vocab.is_valid_value(row.value)


def _prints_result_token(row: CandidateRow, doc: GeoDocument) -> bool:
    """A number or a qualitative result printed on the row's lines (outside historical columns)."""
    for t in spans.tokens_of(doc, row.line_ids):
        if t.historical:
            continue
        w = t.text.strip(".,;:()[]*")
        if any(ch.isdigit() for ch in w) or vocab.is_valid_value(w):
            return True
    return False


def _codes(sig: list[Signal]) -> list[str]:
    return sorted({s.code for s in sig})


def _signals_in_doc(row: CandidateRow, before: list[Signal], others: list[CandidateRow], doc: GeoDocument,
                    covered: set[str]) -> list[Signal]:
    """checks-1 on one row of the final document: S1-S6 recomputed, S7 kept while its line is part of no output
    row (``covered``: lines of the other output rows), S8 recomputed against the other output rows of the panel."""
    sig = check_row(row, doc)
    for s in before:
        if s.code == S7_COVERAGE and not set(s.line_ids) <= set(row.line_ids) | covered:
            sig.append(s)
    if _duplicates(row, others):
        sig.append(Signal(S8_DUPLICATE_NAME, row.row_id, "same_name_same_panel", list(row.line_ids)))
    return sig


def _duplicates(row: CandidateRow, others: list[CandidateRow]) -> bool:
    key = (row.panel, _name_key(row.analyte))
    return any((o.panel, _name_key(o.analyte)) == key for o in others)


def panel_at(doc: GeoDocument, line_id: str) -> str | None:
    """Text of the nearest section title printed above ``line_id`` (as geo-map-1 assigns panels)."""
    pos = {ln.line_id: i for i, ln in enumerate(doc.lines)}
    target = pos.get(line_id, -1)
    best, best_pos = None, -1
    for gr in doc.rows:
        if gr.row_type == "section_title" and gr.analyte:
            p = min((pos[lid] for lid in gr.line_ids if lid in pos), default=-1)
            if best_pos < p < target:
                best, best_pos = gr.analyte, p
    return best


def merge(doc: GeoDocument, rows: list[CandidateRow], row_signals: dict[str, list[Signal]],
          edits: list[Edit] | None, scope_row_ids: list[str] | None = None, shown_line_ids: list[str] | None = None
          ) -> tuple[list[CandidateRow], list[RowOutcome], list[dict]]:
    """Return (output rows in order, one outcome per candidate/added row in output order, rejected edits).

    ``edits`` None: the refiner was called and failed; every flagged row stays ``unresolved``. ``scope_row_ids``:
    rows the refiner was asked to edit (None = all). ``shown_line_ids``: lines the refiner saw (None = all).
    """
    by_id = {r.row_id: r for r in rows}
    scope = set(scope_row_ids) if scope_row_ids is not None else set(by_id)
    shown = set(shown_line_ids) if shown_line_ids is not None else None
    owner = line_owners(doc, rows)
    pos = {ln.line_id: i for i, ln in enumerate(doc.lines)}

    payload_rejects: list[tuple[int, Edit, str]] = []
    per_row: dict[str, list[tuple[int, Edit]]] = {}
    adds: list[tuple[int, Edit]] = []
    for k, e in enumerate(edits or []):
        reason = validate_payload(e)
        if reason is None and e.action in ("replace", "drop"):
            if e.row_id not in by_id:
                reason = "unknown_row"
            elif e.row_id not in scope:
                reason = "row_not_in_scope"
        if reason is not None:
            payload_rejects.append((k, e, reason))
        elif e.action == "add":
            adds.append((k, e))
        else:
            per_row.setdefault(e.row_id, []).append((k, e))

    # fixed point: an edit that fails in the final document is vetoed and the merge recomputed without it, so a
    # withdrawn repair releases its lines and never leaves a stale state behind (bounded by the number of edits)
    vetoed: dict[int, tuple[str, dict]] = {}
    while True:
        state = _attempt(doc, rows, row_signals, per_row, adds, vetoed, shown, owner, pos)
        if not state["failures"]:
            break
        vetoed.update(state["failures"])

    rejected: list[dict] = []
    row_rejects: dict[str, list[dict]] = {}

    def reject(e: Edit, reason: str, fields: dict | None = None) -> None:
        item = {"edit": asdict(e), "reason": reason}
        if fields is not None:
            item["printed_fields"] = fields
        rejected.append(item)
        if e.row_id in by_id:
            row_rejects.setdefault(e.row_id, []).append(item)

    for _, e, reason in payload_rejects:
        reject(e, reason)
    for _, e, reason, fields in state["rejects"]:
        reject(e, reason, fields)

    status, current, alternative, added = state["status"], state["current"], state["alternative"], state["added"]
    seq: list[tuple[tuple, CandidateRow, RowOutcome]] = []
    for i, r in enumerate(rows):                # original rows keep the printed order of their original lines
        st = status[r.row_id]
        before = _codes(row_signals.get(r.row_id, []))
        alt = alternative.get(r.row_id) if st in ("conflict", "unresolved") else None
        seq.append(((_first_pos(r, pos), 0, i), current[r.row_id],
                    RowOutcome(r.row_id, st, before, [] if st == "repaired" else before, alt,
                               row_rejects.get(r.row_id, []))))
    for j, (new, sig, anchor) in enumerate(added):
        seq.append(((anchor, 1, j), new, RowOutcome(new.row_id, "added", [], _codes(sig))))
    seq.sort(key=lambda t: t[0])
    out_rows = [r for _, r, o in seq if o.status != "dropped"]
    return out_rows, [o for _, _, o in seq], rejected


def _first_pos(r: CandidateRow, pos: dict[str, int]) -> int:
    return min((pos.get(lid, 10**9) for lid in r.line_ids), default=10**9)


def _attempt(doc, rows, row_signals, per_row, adds, vetoed, shown, owner, pos) -> dict:
    """One merge with the ``vetoed`` edits withdrawn; ``failures``: edits that fail in the final document."""
    rejects: list[tuple[int, Edit, str, dict | None]] = []
    current = {r.row_id: r for r in rows}
    status: dict[str, str] = {}
    alternative: dict[str, dict] = {}
    claimed: set[str] = set()
    applied: dict[str, tuple[int, Edit]] = {}

    for r in rows:                                     # document order: deterministic claims on free lines
        before = row_signals.get(r.row_id, [])
        es = [(k, e) for k, e in per_row.get(r.row_id, []) if not (e.action == "replace" and all(
            _clean(getattr(r, f)) == _clean(e.fields.get(f)) for f in FIELDS))]   # drop no-op replaces
        status[r.row_id] = "unresolved" if before else "kept"
        if not es:
            continue
        if len(es) > 1:                                # competing proposals: none is applied
            for k, e in es:
                rejects.append((k, e, "multiple_edits_same_row", None))
            if not before:
                status[r.row_id] = "conflict"
                alternative[r.row_id] = {"multiple": [{f: _clean(e.fields.get(f)) for f in FIELDS} for _, e in es]}
            continue
        k, e = es[0]
        if k in vetoed:                                # withdrawn repair: its reading stays next to the original
            reason, fields = vetoed[k]
            alternative[r.row_id] = fields
            rejects.append((k, e, reason, fields))
            continue
        reason, runs, toks = evidence(e, doc, shown, owner, r, claimed)
        if e.action == "drop":
            if reason is None and not _drop_allowed(r, before):
                reason = "drop_without_strong_S6"
            if reason is not None:
                rejects.append((k, e, reason, None))
            elif _prints_result_token(r, doc):         # the line may hold a result: a person decides
                alternative[r.row_id] = {"action": "drop"}
                rejects.append((k, e, "drop_needs_review:result_like_token", None))
            else:
                status[r.row_id] = "dropped"
            continue
        fields = _printed_fields(runs, toks) if reason is None else None
        if reason is None and not fields["analyte"]:
            reason = "empty_analyte"
        if reason is not None:
            rejects.append((k, e, reason, None))
            continue
        if not before:                                 # an unflagged row is never rewritten
            status[r.row_id] = "conflict"
            alternative[r.row_id] = fields
            continue
        extra_lines = [lid for lid in e.evidence_line_ids if lid not in r.line_ids]
        current[r.row_id] = replace(r, line_ids=sorted(list(r.line_ids) + extra_lines, key=pos.__getitem__),
                                    mapping_notes=list(r.mapping_notes) + ["refined"], **fields)
        claimed.update(extra_lines)
        status[r.row_id] = "repaired"
        alternative[r.row_id] = fields
        applied[r.row_id] = (k, e)

    added: list[tuple[CandidateRow, list[Signal], int]] = []
    add_edit: dict[str, int] = {}
    for n, (k, e) in enumerate(adds, start=1):
        if k in vetoed:
            rejects.append((k, e, *vetoed[k]))
            continue
        reason, runs, toks = evidence(e, doc, shown, owner, None, claimed)
        fields = _printed_fields(runs, toks) if reason is None else None
        if reason is None and not (fields["analyte"] and fields["value"]):
            reason = "add_without_analyte_and_value"
        if reason is not None:
            rejects.append((k, e, reason, None))
            continue
        anchor_line = toks[runs["value"][0]].line_id
        new = CandidateRow(row_id=f"a{n}", panel=panel_at(doc, anchor_line), comment=None,
                           line_ids=sorted(e.evidence_line_ids, key=pos.__getitem__), mapping_notes=["added"],
                           **fields)
        claimed.update(e.evidence_line_ids)
        added.append((new, check_row(new, doc), pos[anchor_line]))
        add_edit[new.row_id] = k

    # final document: every repair must be clean in it, and no addition may duplicate another output row's name
    final = [current[r.row_id] for r in rows if status[r.row_id] != "dropped"] + [a for a, _, _ in added]
    failures: dict[int, tuple[str, dict]] = {}
    for r in rows:
        if status[r.row_id] != "repaired":
            continue
        others = [o for o in final if o.row_id != r.row_id]
        covered = {lid for o in others for lid in o.line_ids}
        sig = _signals_in_doc(current[r.row_id], row_signals.get(r.row_id, []), others, doc, covered)
        if sig:
            failures[applied[r.row_id][0]] = ("signals_remaining:" + ",".join(_codes(sig)),
                                              {f: getattr(current[r.row_id], f) for f in FIELDS})
    for new, _, _ in added:
        if _duplicates(new, [o for o in final if o.row_id != new.row_id]):
            failures[add_edit[new.row_id]] = ("add_duplicate_name", {f: getattr(new, f) for f in FIELDS})
    return {"status": status, "current": current, "alternative": alternative, "added": added,
            "rejects": rejects, "failures": failures}


def outcome_dict(o: RowOutcome) -> dict:
    d = asdict(o)
    d["needs_review"] = o.needs_review
    d["in_output"] = o.status != "dropped"
    return d


__all__ = ["MERGE_ID", "evidence", "line_owners", "merge", "outcome_dict", "panel_at", "validate_payload"]
