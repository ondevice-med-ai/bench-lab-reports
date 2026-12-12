"""``refine-1``: request construction and response parsing for the LLM reviewer (D-DESIGN.md section 3 [5]).

The model call itself belongs to the runner (same server, decoding and persistence as the other arms); this
module is pure: it renders the lines and rows the router selected and turns the raw response into ``Edit``s.
Parsing is ``json.loads`` (duplicate keys refused) plus schema validation, never repair.
"""

from __future__ import annotations

import json

from ..geo.types import GeoDocument
from ..scoring.cli import load_schema, schema_errors
from .merge import STRUCTURAL, line_owners
from .route import RouteDecision
from .types import FIELDS, CandidateRow, Edit, Signal

REFINE_ID = "refine-1"
DELTA_SCHEMA = "d-delta-1"


def shown_rows(rows: list[CandidateRow], decision: RouteDecision) -> tuple[list[CandidateRow], set[str]]:
    """Rows rendered in the request (editable ones plus unflagged rows printed on the shown lines, as context)
    and the ids of the editable rows."""
    editable = set(decision.row_ids)
    lines = set(decision.line_ids)
    out = [r for r in rows if r.row_id in editable or set(r.line_ids) & lines]
    return out, editable


def render_input(doc: GeoDocument, rows: list[CandidateRow], row_signals: dict[str, list[Signal]],
                 decision: RouteDecision) -> str:
    owner = line_owners(doc, rows)
    shown, editable = shown_rows(rows, decision)
    out = ["SOURCE LINES:"]
    for lid in decision.line_ids:
        ln = doc.line(lid)
        if ln is None:
            continue
        o = owner.get(lid)
        tag = "title/header" if o == STRUCTURAL else (o if o else "no row")
        out.append(f"{ln.line_id} [{tag}] | {ln.layout_text.rstrip()}")
    out += ["", "ROWS:"]
    for r in shown:
        item = {"row_id": r.row_id, "editable": r.row_id in editable}
        item |= {f: getattr(r, f) for f in FIELDS}
        item["lines"] = list(r.line_ids)
        item["checks"] = sorted({s.code for s in row_signals.get(r.row_id, [])})
        out.append(json.dumps(item, ensure_ascii=False))
    if not shown:
        out.append("(none)")
    return "\n".join(out) + "\n"


def build_messages(prompt: str, user_text: str) -> list[dict]:
    return [{"role": "user", "content": [{"type": "text", "text": prompt.rstrip() + "\n\n" + user_text}]}]


class _DuplicateKey(ValueError):
    pass


def _no_duplicates(pairs: list[tuple[str, object]]) -> dict:
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise _DuplicateKey(keys)
    return dict(pairs)


def parse_edits(raw: str | None) -> tuple[list[Edit] | None, str | None]:
    """(edits, None) on a valid response, (None, reason) otherwise. No repair."""
    if raw is None:
        return None, "no_output"
    try:
        obj = json.loads(raw, object_pairs_hook=_no_duplicates)
    except _DuplicateKey:
        return None, "duplicate_key"
    except ValueError:
        return None, "invalid_json"
    if schema_errors(obj, load_schema(DELTA_SCHEMA)):
        return None, "schema_invalid"
    edits = [Edit(action=e["action"], row_id=e["row_id"], fields={f: e.get(f) for f in FIELDS},
                  evidence_line_ids=list(e["evidence_line_ids"])) for e in obj["edits"]]
    return edits, None
