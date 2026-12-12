"""``route-1``: decide whether and how the refiner is called for one document (D-DESIGN.md section 3 [4])."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from ..geo.types import GeoDocument
from .types import SD_DOCUMENT, CandidateRow, Signal

ROUTE_ID = "route-1"
MODES = ("none", "on_demand", "always")
NEIGHBOUR_LINES = 2


@dataclass
class RouteDecision:
    call: bool
    scope: str                      # "none" | "targeted" | "document"
    row_ids: list[str] = field(default_factory=list)    # rows shown to the refiner
    line_ids: list[str] = field(default_factory=list)   # source lines shown to the refiner, document order
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def decide(mode: str, rows: list[CandidateRow], row_signals: dict[str, list[Signal]], extra_signals: list[Signal],
           doc: GeoDocument) -> RouteDecision:
    if mode not in MODES:
        raise ValueError(f"unknown routing mode {mode!r}")
    all_lines = [ln.line_id for ln in doc.lines]
    all_rows = [r.row_id for r in rows]
    if mode == "none":
        return RouteDecision(False, "none", reasons=["mode_none"])
    if not all_lines:                                   # no text layer: nothing to show, no request in any mode
        return RouteDecision(False, "none", reasons=["no_text"])
    if mode == "always":
        return RouteDecision(True, "document", all_rows, all_lines, ["mode_always"])

    flagged = [r for r in rows if row_signals.get(r.row_id)]
    uncovered = [s for s in extra_signals if s.code != SD_DOCUMENT and s.line_ids]
    sd = [s for s in extra_signals if s.code == SD_DOCUMENT]
    if sd:
        return RouteDecision(True, "document", all_rows, all_lines, [f"{s.code}:{s.detail}" for s in sd])
    if not flagged and not uncovered:
        return RouteDecision(False, "none", reasons=["no_signal"])

    pos = {lid: i for i, lid in enumerate(all_lines)}
    keep: set[int] = set()
    for r in flagged:
        for lid in r.line_ids:
            if lid in pos:
                i = pos[lid]
                keep.update(range(max(0, i - NEIGHBOUR_LINES), min(len(all_lines), i + NEIGHBOUR_LINES + 1)))
        for s in row_signals[r.row_id]:                 # evidence lines of a signal (S7: the uncovered line)
            for lid in s.line_ids:
                if lid in pos:
                    i = pos[lid]
                    keep.update(range(max(0, i - NEIGHBOUR_LINES), min(len(all_lines), i + NEIGHBOUR_LINES + 1)))
    for s in uncovered:
        for lid in s.line_ids:
            if lid in pos:
                i = pos[lid]
                keep.update(range(max(0, i - NEIGHBOUR_LINES), min(len(all_lines), i + NEIGHBOUR_LINES + 1)))
    reasons = sorted({s.code for r in flagged for s in row_signals[r.row_id]} | {s.code for s in uncovered})
    return RouteDecision(True, "targeted", [r.row_id for r in flagged], [all_lines[i] for i in sorted(keep)],
                         reasons)
