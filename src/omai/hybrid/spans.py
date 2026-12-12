"""Token-span alignment of extraction fields to printed text lines (shared by checks-1 and merge-1).

A field is *printed* on a set of lines when it equals a run of whole consecutive tokens of those lines (joined by
single spaces, or glued without spaces). Runs follow document reading order and may cross a line boundary only
between two consecutive text lines of the same page. The fields of one row are assigned to non-overlapping runs
(every printed token is used at most once) with two order constraints that hold on laboratory reports of every
layout seen so far: the analyte is printed before the value, and the value before the reference range.
No substring of a token ever counts as printed (``2`` is not printed inside ``12``). Tokens the reader placed under
a historical column ("Previous") are identified by position and never belong to a field.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..geo.types import GeoDocument
from .types import FIELDS

_MAX_EXTRA_TOKENS = 3
_GLUE_GAP_PT = 8.0     # glued matching ("<0.5" for "< 0.5") only across gaps this small (same printed cell)


@dataclass(frozen=True)
class Tok:
    line_id: str
    pos: int          # position of the line in the document (reading order)
    page: int
    text: str
    x0: float = 0.0
    x1: float = 0.0
    historical: bool = False


def historical_positions(doc: GeoDocument) -> set[tuple[str, str, float]]:
    """(line id, text, x0) of every word the reader placed under a historical column."""
    out = set()
    for gr in doc.rows:
        for h in (gr.extra or {}).get("historical") or []:
            if isinstance(h, dict):
                for lid in gr.line_ids:
                    out.add((lid, h["text"], round(float(h["x0"]), 2)))
    return out


def tokens_of(doc: GeoDocument, line_ids: list[str]) -> list[Tok]:
    pos = {ln.line_id: i for i, ln in enumerate(doc.lines)}
    hist = historical_positions(doc)
    out: list[Tok] = []
    for lid in sorted({lid for lid in line_ids if lid in pos}, key=pos.__getitem__):
        ln = doc.lines[pos[lid]]
        out.extend(Tok(lid, pos[lid], ln.page, w.text, w.x0, w.x1, (lid, w.text, round(w.x0, 2)) in hist)
                   for w in ln.words)
    return out


def _norm(v: str) -> str:
    return " ".join(v.split())


def field_runs(value: str, toks: list[Tok]) -> list[tuple[int, int]]:
    """All runs [i, j) of whole tokens that print ``value``."""
    v = _norm(value)
    if not v:
        return []
    glued = v.replace(" ", "")
    max_len = len(v.split()) + _MAX_EXTRA_TOKENS
    runs = []
    for i in range(len(toks)):
        acc_glued = ""
        for j in range(i, min(len(toks), i + max_len)):
            if toks[j].historical:
                break
            if j > i and not (toks[j].page == toks[j - 1].page and toks[j].pos - toks[j - 1].pos in (0, 1)):
                break
            acc_glued += toks[j].text
            if len(acc_glued) > len(glued):
                break
            if acc_glued == glued:
                spaced = " ".join(t.text for t in toks[i:j + 1]) == v
                tight = all(toks[k].pos == toks[k - 1].pos and toks[k].x0 - toks[k - 1].x1 <= _GLUE_GAP_PT
                            for k in range(i + 1, j + 1))     # glued only inside one printed cell
                if spaced or tight:
                    runs.append((i, j + 1))
                break
    return runs


def assign(fields: dict, toks: list[Tok]) -> dict[str, tuple[int, int]] | None:
    """Non-overlapping runs for every non-empty field (order constraints above), or None if impossible."""
    wanted = [f for f in FIELDS if fields.get(f) and _norm(str(fields[f]))]
    cands = {f: field_runs(str(fields[f]), toks) for f in wanted}
    if any(not cands[f] for f in wanted):
        return None
    order = sorted(wanted, key=lambda f: (len(cands[f]), FIELDS.index(f)))
    chosen: dict[str, tuple[int, int]] = {}

    def ok(f: str, run: tuple[int, int]) -> bool:
        if any(not (run[1] <= r[0] or r[1] <= run[0]) for r in chosen.values()):
            return False
        a, v, rr = chosen.get("analyte"), chosen.get("value"), chosen.get("reference_range")
        if f == "analyte":
            a = run
        elif f == "value":
            v = run
        elif f == "reference_range":
            rr = run
        if a and v and not a[1] <= v[0]:
            return False
        if v and rr and not v[0] < rr[0]:
            return False
        return True

    def search(k: int) -> bool:
        if k == len(order):
            return True
        f = order[k]
        for run in cands[f]:
            if ok(f, run):
                chosen[f] = run
                if search(k + 1):
                    return True
                del chosen[f]
        return False

    return dict(chosen) if search(0) else None


def leftover(toks: list[Tok], runs: dict[str, tuple[int, int]]) -> list[Tok]:
    """Tokens not used by any run, minus the tokens under a historical column."""
    used = {i for a, b in runs.values() for i in range(a, b)}
    return [t for i, t in enumerate(toks) if i not in used and not t.historical]


def used_lines(toks: list[Tok], runs: dict[str, tuple[int, int]]) -> list[str]:
    """Lines printing part of a field, in document order."""
    seen: dict[str, int] = {}
    for a, b in runs.values():
        for i in range(a, b):
            seen[toks[i].line_id] = toks[i].pos
    return sorted(seen, key=seen.__getitem__)


def one_block(toks: list[Tok], runs: dict[str, tuple[int, int]]) -> bool:
    """All fields printed on consecutive lines of one page (one table row, possibly wrapped)."""
    lines = {(toks[i].page, toks[i].pos) for a, b in runs.values() for i in range(a, b)}
    if not lines:
        return True
    pages = {pg for pg, _ in lines}
    ps = sorted(p for _, p in lines)
    return len(pages) == 1 and ps[-1] - ps[0] == len(ps) - 1


def printed_text(toks: list[Tok], run: tuple[int, int]) -> str:
    """The printed transcription of a run (source tokens joined by single spaces)."""
    return " ".join(t.text for t in toks[run[0]:run[1]])
