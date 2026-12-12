"""``geo-reader-1``: deterministic geometric reader of the native text layer of laboratory-report PDFs.

Three layers per page:
  1. words from the text layer (pypdfium2) clustered into visual lines by vertical position;
  2. column detection (analyte-name column by the densest left edge, value column as the leftmost dense column of
     simple numbers right of it, unit column after the value) with a global value-column prior built from the
     pages whose detection is reliable;
  3. per-line role assignment (analyte, value, unit, reference range) and row typing (analyte, header, section
     title, noise).

Geometry and character classes do the work; the only vocabulary (table-header words) lives in
:mod:`omai.geo.lexicon` as multilingual data. Page-size dependent constants are scaled to the page width
(the reference values hold for A4 portrait). Every row keeps the id of the text line it came from.
No model, ground truth or clinical catalogue is used.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium

from . import lexicon
from .types import READER_ID, GeoDocument, GeoLine, GeoRow, GeoWord

READER_VERSION = "1.2.0"   # 1.2.0: historical bands end at the next table header, positions recorded

_DEFAULT_Y_TOLERANCE = 5
_REF_PAGE_WIDTH = 595.0          # A4 portrait, points: reference for the scaled constants below
_HEADER_X_CUTOFF_REF = 150.0     # fallback value-column cutoff when the analyte column is undetectable
_MAX_ANALYTE_X_REF = 250.0       # analyte names never start in the right part of the page
_HIST_WIDTH_REF = 650.0          # histogram span
_CONFIDENCE_THRESHOLD = 6        # min tokens in the peak bin to consider the value column reliable
_TOP_MARGIN_PT = 15.0            # rows starting this close to the top edge are page headers
_CHAR_WIDTH_PT = 4.0             # layout_text: points per character column
_WORD_GAP_FACTOR = 0.6           # split a word when the gap between glyphs exceeds this share of the glyph height

_VALUE_WITH_FLAG_UNIT = re.compile(r"^(-?\d[\d.,]*)\s*([><⇑⇓↑↓▲▼≤≥])\s+(\S.*)$")
_VALUE_CANDIDATE_RE = re.compile(r"^(?:[<>≤≥]=?)?-?\d{1,7}([.,]\d{1,4})?$")
_COMPARATOR_NUMBER_RE = re.compile(r"^(?:[<>≤≥]=?)\s*-?\d[\d.,]*$")
_TITLE_HEIGHT_RATIO = 1.08       # a no-value line printed this much taller than the result rows is a section title
_SMALL_TEXT_RATIO = 0.90        # all-caps lines printed smaller than the result rows are metadata, not titles
_SERVICE_MARKER_RE = re.compile(r"\[\d{1,2}\]")      # bracketed reference marks printed before a name
_FLAG_CHARS = frozenset("><⇑⇓↑↓▲▼≤≥")
_DASH_CHARS = frozenset("-–−")


@dataclass(frozen=True)
class _Word:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str


@dataclass
class _Column:
    x_min: float
    x_max: float
    confidence: int

    def contains(self, x: float, tolerance: float = 0.0) -> bool:
        return (self.x_min - tolerance) <= x <= (self.x_max + tolerance)


@dataclass
class _Layout:
    value_col: _Column
    analyte_col: _Column | None = None
    unit_col: _Column | None = None
    low_confidence: bool = False
    used_prior: bool = False


@dataclass
class _Parsed:
    row_type: str
    analyte: str | None = None
    value: str | None = None
    unit: str | None = None
    range: str | None = None
    confidence: float | None = None
    uncertain: bool = False
    historical: list[dict] | None = None     # {"text", "x0"} of the words under a historical column


@dataclass
class _Geometry:
    width: float
    max_analyte_x: float
    header_x_cutoff: float
    hist_width: float

    @classmethod
    def for_width(cls, width: float) -> _Geometry:
        s = width / _REF_PAGE_WIDTH if width > 0 else 1.0
        return cls(width, _MAX_ANALYTE_X_REF * s, _HEADER_X_CUTOFF_REF * s, max(_HIST_WIDTH_REF, width + 55.0))


# --------------------------------------------------------------------------- character classes

def _has_alnum(t: str) -> bool:
    return any(ch.isalnum() for ch in t)


def _has_alpha(t: str) -> bool:
    return any(ch.isalpha() for ch in t)


def _is_numeric(text: str) -> bool:
    return bool(re.match(r"^-?\d", text.strip().replace(",", ".")))


def _is_flag(text: str) -> bool:
    t = text.strip()
    return len(t) == 1 and t in _FLAG_CHARS


def _is_value_candidate(text: str) -> bool:
    """A simple measurement number (not a date, time, phone number or long code)."""
    return bool(_VALUE_CANDIDATE_RE.match(text.strip()))


def _is_marker(text: str) -> bool:
    return bool(_SERVICE_MARKER_RE.fullmatch(text.strip()))


def _parse_value_str(text: str) -> tuple[str, str | None]:
    m = _VALUE_WITH_FLAG_UNIT.match(text.strip())
    if m:
        return m.group(1), m.group(3)
    return re.sub(r"\s*[<>⇑⇓↑↓▲▼≤≥].*$", "", text.strip()).strip(), None


# --------------------------------------------------------------------------- histograms

def _histogram(xs: list[float], start: float, bin_size: int, n_bins: int) -> list[int]:
    hist = [0] * n_bins
    for x in xs:
        idx = int((x - start) / bin_size)
        if 0 <= idx < n_bins:
            hist[idx] += 1
    return hist


def _median_col(cols: list[tuple[float, float]]) -> tuple[float, float]:
    lo = sorted(x for x, _ in cols)
    hi = sorted(x for _, x in cols)
    return lo[len(lo) // 2], hi[len(hi) // 2]


def _expand(hist: list[int], peak: int) -> tuple[int, int]:
    lo = peak
    while lo > 0 and hist[lo - 1] >= 1:
        lo -= 1
    hi = peak
    while hi < len(hist) - 1 and hist[hi + 1] >= 1:
        hi += 1
    return lo, hi


def _confidence(value_text: str | None, unit: str | None, low_confidence: bool, fallback: bool) -> float:
    """Multiplicative penalties: descriptive value 0.85, no unit 0.90, prior layout 0.80, fallback pass 0.85."""
    score = 1.0
    if value_text and not _is_value_candidate(value_text.split()[0]):
        score *= 0.85
    if unit is None:
        score *= 0.90
    if low_confidence:
        score *= 0.80
    if fallback:
        score *= 0.85
    return round(score, 3)


# --------------------------------------------------------------------------- layer 1: words and lines

def _page_words(page: pdfium.PdfPage) -> list[_Word]:
    """Whitespace-separated tokens with top-left-origin boxes, rebuilt from the glyphs of the text layer."""
    height = page.get_height()
    tp = page.get_textpage()
    try:
        n = tp.count_chars()
        words: list[_Word] = []
        cur: list[tuple[str, float, float, float, float]] = []

        def flush() -> None:
            if cur:
                text = "".join(c[0] for c in cur)
                if text.strip():
                    words.append(_Word(min(c[1] for c in cur), min(c[2] for c in cur),
                                       max(c[3] for c in cur), max(c[4] for c in cur), text))
                cur.clear()

        full = tp.get_text_range(0, n, errors="strict") if n else ""
        if len(full) != n:                # one UTF-16 unit per glyph is expected; fall back to per-glyph reads
            full = "".join(tp.get_text_range(i, 1) or "\x00" for i in range(n))
        for i in range(n):
            ch = full[i]
            if ch.isspace() or ch in ("\x00", "￾", "\x02"):
                flush()
                continue
            # Loose boxes use the font ascent/descent, so punctuation and digits share one vertical extent.
            left, bottom, right, top = tp.get_charbox(i, loose=True)
            x0, x1, y0, y1 = left, right, height - top, height - bottom
            if cur:
                prev = cur[-1]
                gap = x0 - prev[3]
                glyph_h = max(prev[4] - prev[2], y1 - y0, 1.0)
                same_line = abs(y0 - prev[2]) <= glyph_h * 0.5
                if not same_line or gap > _WORD_GAP_FACTOR * glyph_h or x0 < prev[1] - 1.0:
                    flush()
            cur.append((ch, x0, y0, x1, y1))
        flush()
        return words
    finally:
        tp.close()


def _cluster_lines(words: list[_Word], y_tolerance: int) -> list[list[_Word]]:
    if not words:
        return []
    ordered = sorted(words, key=lambda w: (w.y0, w.x0))
    rows: list[list[_Word]] = []
    current = [ordered[0]]
    anchor = ordered[0].y0
    for w in ordered[1:]:
        if abs(w.y0 - anchor) <= y_tolerance:
            current.append(w)
        else:
            rows.append(sorted(current, key=lambda v: v.x0))
            current, anchor = [w], w.y0
    rows.append(sorted(current, key=lambda v: v.x0))
    return rows


def _layout_text(words: list[_Word]) -> str:
    buf = ""
    for w in words:
        col = int(w.x0 / _CHAR_WIDTH_PT)
        if len(buf) < col:
            buf += " " * (col - len(buf))
        elif buf and not buf.endswith(" "):
            buf += " "
        buf += w.text
    return buf.rstrip()


# --------------------------------------------------------------------------- historical columns

_Band = tuple[float, float, float]          # (y of the header line, x_min, x_max)


def _is_table_header(row: list[_Word]) -> bool:
    return sum(1 for w in row if lexicon.is_header_value_word(w.text) or lexicon.is_header_name(w.text)) >= 2


def _historical_bands(rows: list[list[_Word]]) -> list[_Band]:
    """x-bands under historical column headers ("Previous", "Precedente"...) of table-header lines.

    A header line has at least two header words (lexicon) besides the historical one. The band runs from the
    midpoint after the previous header word to just before the next header word, so it never covers the
    neighbouring columns. A table header without a historical column is recorded as an empty band (lo > hi): it
    ends the bands of the table above, so a new table never inherits a stale historical column."""
    bands: list[_Band] = []
    for row in rows:
        if not row or not _is_table_header(row):
            continue
        y = min(w.y0 for w in row)
        hist = [i for i, w in enumerate(row) if lexicon.is_historical_header(w.text)]
        if not hist:
            bands.append((y, 0.0, -1.0))
            continue
        for i in hist:
            left = (row[i - 1].x1 + row[i].x0) / 2 if i > 0 else row[i].x0 - 15.0
            right = row[i + 1].x0 - 2.0 if i + 1 < len(row) else row[i].x1 + 40.0
            bands.append((y, left, right))
    return bands


def _bands_for(bands: list[_Band], y0: float) -> list[tuple[float, float]]:
    """Bands of the closest header above ``y0`` (headers repeat per table)."""
    above = [b for b in bands if b[0] < y0]
    if not above:
        return []
    top = max(b[0] for b in above)
    return [(lo, hi) for y, lo, hi in above if y == top]


def _historical_like(text: str) -> bool:
    t = text.strip()
    return _is_numeric(t) or bool(_COMPARATOR_NUMBER_RE.match(t)) or lexicon.is_short_result(t) or _is_flag(t)


def _split_historical(words: list[_Word], bands: list[tuple[float, float]]) -> tuple[list[_Word], list[_Word]]:
    if not bands:
        return words, []
    keep, hist = [], []
    for k, w in enumerate(words):
        cx = (w.x0 + w.x1) / 2
        if k > 0 and _historical_like(w.text) and any(lo <= cx <= hi for lo, hi in bands):
            hist.append(w)
        else:
            keep.append(w)
    return keep, hist


# --------------------------------------------------------------------------- layer 2: columns

def _detect_columns(rows: list[list[_Word]], geo: _Geometry, bin_size: int = 20, min_count: int = 3,
                    tolerance: float = 15.0, bands: list[_Band] | None = None) -> _Layout | None:
    if bands:
        rows = [_split_historical(r, _bands_for(bands, min(w.y0 for w in r)))[0] if r else r for r in rows]
    n_bins = int(geo.hist_width / bin_size) + 1
    name_xs: list[float] = []
    for row in rows:
        for w in row:
            t = w.text.strip()
            if not _is_numeric(t) and not _is_flag(t) and t not in _DASH_CHARS and not _is_marker(t) \
                    and w.x0 <= geo.max_analyte_x:
                name_xs.append(w.x0)
                break
    analyte_col = None
    if len(name_xs) >= min_count:
        hist = _histogram(name_xs, 0.0, bin_size, n_bins)
        peak = max(range(n_bins), key=lambda i: hist[i])
        if hist[peak] >= min_count:
            lo, hi = _expand(hist, peak)
            analyte_col = (lo * bin_size - tolerance, (hi + 1) * bin_size + tolerance)

    cutoff = analyte_col[1] if analyte_col is not None else geo.header_x_cutoff
    value_xs = [w.x0 for row in rows for w in row if _is_value_candidate(w.text) and w.x0 >= cutoff]
    value_col = None
    hist_val: list[int] = []
    start_bin = None
    if len(value_xs) >= min_count:
        n_bins_v = int((geo.hist_width - cutoff) / bin_size) + 1
        hist_val = _histogram(value_xs, cutoff, bin_size, n_bins_v)
        start_bin = next((i for i, c in enumerate(hist_val) if c >= min_count), None)
        if start_bin is not None:
            _, end_bin = _expand(hist_val, start_bin)
            value_col = (cutoff + start_bin * bin_size - tolerance, cutoff + (end_bin + 1) * bin_size + tolerance)
    if value_col is None:
        return None
    value_conf = hist_val[start_bin]

    unit_xs: list[float] = []
    v_min, v_max = value_col
    for row in rows:
        vi = next((i for i, w in enumerate(row) if _is_numeric(w.text) and v_min <= w.x0 <= v_max), None)
        if vi is None:
            continue
        k = vi + 1
        if k < len(row) and _is_flag(row[k].text):
            k += 1
        for w in row[k:]:
            if not _is_numeric(w.text) and not _is_flag(w.text) and w.text.strip() not in _DASH_CHARS:
                unit_xs.append(w.x0)
                break
    unit_col = None
    if len(unit_xs) >= min_count:
        hist = _histogram(unit_xs, 0.0, bin_size, n_bins)
        peak = max(range(n_bins), key=lambda i: hist[i])
        if hist[peak] >= min_count:
            lo, hi = _expand(hist, peak)
            unit_col = (lo * bin_size - tolerance, (hi + 1) * bin_size + tolerance)

    return _Layout(value_col=_Column(value_col[0], value_col[1], value_conf),
                   analyte_col=_Column(analyte_col[0], analyte_col[1], 0) if analyte_col else None,
                   unit_col=_Column(unit_col[0], unit_col[1], 0) if unit_col else None)


def _resolve_layout(rows: list[list[_Word]], geo: _Geometry, prior: tuple[float, float] | None,
                    seen: list[tuple[float, float]], bands: list[_Band] | None = None
                    ) -> tuple[_Layout | None, float]:
    layout = _detect_columns(rows, geo, bands=bands)
    low = layout is None or layout.value_col.confidence < _CONFIDENCE_THRESHOLD
    if low and prior is not None:
        pl = _Layout(value_col=_Column(prior[0], prior[1], 0), low_confidence=True, used_prior=True)
        if layout is not None and layout.analyte_col is not None:
            pl.analyte_col = layout.analyte_col
        layout = pl
    elif layout is None and seen:
        m = _median_col(seen)
        layout = _Layout(value_col=_Column(m[0], m[1], 0))
    if layout is not None:
        seen.append((layout.value_col.x_min, layout.value_col.x_max))
    return layout, (15.0 if layout is not None and layout.low_confidence else 0.0)


# --------------------------------------------------------------------------- layer 3: rows

def _locate_value(words: list[_Word], layout: _Layout | None, extra: float) -> tuple[int | None, bool]:
    def value_token(w: _Word) -> bool:
        t = w.text.strip()
        return _has_alnum(t) and not _is_flag(t) and t not in _DASH_CHARS and not _is_marker(t)

    if layout is None:
        return next((i for i, w in enumerate(words) if _is_numeric(w.text)), None), False
    vc = layout.value_col
    idx = next((i for i, w in enumerate(words) if _is_value_candidate(w.text) and vc.contains(w.x0, extra)), None)
    if idx is None:
        idx = next((i for i, w in enumerate(words) if value_token(w) and vc.contains(w.x0)), None)
    if idx is None:
        idx = next((i for i, w in enumerate(words)
                    if value_token(w) and (vc.x_min - 25 - extra) <= w.x0 <= (vc.x_max + extra)), None)
        if idx is not None:
            return idx, True
    return idx, False


def _analyte_name(words: list[_Word], vi: int | None, layout: _Layout | None) -> tuple[str | None, list[_Word]]:
    span = words[:vi] if vi is not None else words
    name_words = [w for w in span if not _is_marker(w.text) and _has_alnum(w.text.strip())]
    if layout is not None and layout.analyte_col is not None and vi is not None:
        cut = (layout.analyte_col.x_max + layout.value_col.x_min) / 2
        name_words = [w for w in name_words if w.x0 < cut]
    analyte = " ".join(w.text for w in name_words).strip() or None
    if not analyte:
        return None, []
    # Structural noise: no letter, key-value separators, or free text (more than 7 tokens).
    if not _has_alpha(analyte) or ":" in analyte or "=" in analyte or " / " in analyte or len(name_words) > 7:
        return None, []
    if layout is not None and layout.analyte_col is not None and not layout.analyte_col.contains(name_words[0].x0):
        return None, []
    return analyte, name_words


def _row_type(analyte: str, value_text: str | None, vi: int | None, y0: float) -> str | None:
    if vi is None:
        return "section_title" if analyte == analyte.upper() and len(analyte) > 3 else "noise"
    if analyte == analyte.upper() and not _is_value_candidate(value_text) and len(value_text) <= 3 \
            and not lexicon.is_short_result(value_text) and not _COMPARATOR_NUMBER_RE.match(value_text):
        return "section_title"
    if lexicon.is_header_value_word(value_text) or (lexicon.is_header_name(analyte)
                                                    and not _is_value_candidate(value_text)):
        return "header"
    if re.fullmatch(r"[A-Z][A-Z0-9\-]{0,4},", value_text):        # cut-off list fragment such as "PLT,"
        return "noise"
    if y0 < _TOP_MARGIN_PT:
        return "header"
    return None


def _infer_row(words: list[_Word], layout: _Layout | None, extra: float,
               bands: list[tuple[float, float]] | None = None) -> _Parsed:
    words = [w for w in words if w.text.strip()]
    if not words:
        return _Parsed("noise")
    words, hist = _split_historical(words, bands or [])
    p = _infer_fields(words, layout, extra)
    if hist and p.row_type == "analyte":       # by position: the same text elsewhere on the line is not historical
        p.historical = [{"text": w.text, "x0": round(w.x0, 2)} for w in hist]
    return p


def _infer_fields(words: list[_Word], layout: _Layout | None, extra: float) -> _Parsed:
    vi, fallback = _locate_value(words, layout, extra)
    if vi == 0:
        return _Parsed("noise")
    analyte, name_words = _analyte_name(words, vi, layout)
    if analyte is None:
        return _Parsed("noise")
    y0 = min(w.y0 for w in words)
    value_text = words[vi].text if vi is not None else None
    rt = _row_type(analyte, value_text, vi, y0)
    if rt is not None:
        return _Parsed(rt, analyte=analyte if rt in ("section_title", "header") else None)

    k = vi + 1
    flag = None
    if k < len(words) and _is_flag(words[k].text):
        flag = words[k].text
        k += 1
    unit_tokens: list[str] = []
    range_tokens: list[str] = []
    if layout is not None and layout.unit_col is not None:
        for w in words[k:]:
            (unit_tokens if layout.unit_col.x_min <= w.x0 <= layout.unit_col.x_max else range_tokens).append(w.text)
    else:
        collecting = True
        for w in words[k:]:
            if collecting and not _is_numeric(w.text) and not _is_flag(w.text) and w.text.strip() not in _DASH_CHARS:
                unit_tokens.append(w.text)
            else:
                collecting = False
                range_tokens.append(w.text)
    unit = " ".join(unit_tokens) or None
    return _Parsed("analyte", analyte=analyte, value=value_text + (f" {flag}" if flag else ""), unit=unit,
                   range=" ".join(range_tokens) or None,
                   confidence=_confidence(value_text, unit, layout.low_confidence if layout else False, fallback),
                   uncertain=fallback)


def _median(xs: list[float]) -> float | None:
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else None


def _retitle(rows: list[list[_Word]], parsed: list[_Parsed], layout: _Layout | None, geo: _Geometry) -> None:
    """Section titles by geometry: a short, value-free, alphabetic line in the analyte column printed taller
    than the result rows of the page is a section title (whatever its case); an all-caps "title" printed smaller
    than the result rows is page metadata (patient/specimen header boxes) and becomes noise."""
    ref = _median([w.y1 - w.y0 for row, p in zip(rows, parsed, strict=True) if p.row_type == "analyte"
                   for w in row])
    if not ref:
        return
    for i, (row, p) in enumerate(zip(rows, parsed, strict=True)):
        if p.row_type not in ("noise", "section_title") or not row:
            continue
        words = [w for w in row if _has_alnum(w.text)]
        h = _median([w.y1 - w.y0 for w in words]) or 0.0
        if p.row_type == "section_title":
            if h < _SMALL_TEXT_RATIO * ref:
                parsed[i] = _Parsed("noise")
            continue
        text = " ".join(w.text for w in words)
        if not words or len(words) > 6 or not all(_has_alpha(w.text) and not _is_numeric(w.text) for w in words):
            continue
        if any(ch in text for ch in ":=/") or text.rstrip().endswith(".") or lexicon.is_header_name(text):
            continue
        if layout is not None and layout.analyte_col is not None and not layout.analyte_col.contains(words[0].x0):
            continue
        if layout is None and words[0].x0 > geo.max_analyte_x:
            continue
        if not words[0].text[:1].isupper():
            continue
        if h >= _TITLE_HEIGHT_RATIO * ref:
            p.row_type, p.analyte = "section_title", text


# --------------------------------------------------------------------------- public API

def read_pdf(path: Path, y_tolerance: int = _DEFAULT_Y_TOLERANCE) -> GeoDocument:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    doc = pdfium.PdfDocument(str(path))
    try:
        pages = []
        for i in range(len(doc)):
            page = doc[i]
            geo = _Geometry.for_width(page.get_width())
            pages.append((geo, _cluster_lines(_page_words(page), y_tolerance)))
            page.close()
    finally:
        doc.close()

    page_bands: list[list[_Band]] = []
    inherited: list[_Band] = []
    last_width = None
    for geo, rows in pages:
        own = _historical_bands(rows)
        # rows above the first header of the page continue the table of the previous page (same width only);
        # the bands of the last table of the page carry over to the next page
        carried = [(-1.0, lo, hi) for _, lo, hi in inherited] if inherited and geo.width == last_width else []
        page_bands.append(carried + own)
        if own:
            top = max(y for y, _, _ in own)
            inherited = [(y, lo, hi) for y, lo, hi in own if y == top and lo <= hi]
        elif not carried:
            inherited = []
        last_width = geo.width

    reliable = []
    for (geo, rows), bands in zip(pages, page_bands, strict=True):
        lay = _detect_columns(rows, geo, bands=bands)
        if lay is not None and lay.value_col.confidence >= _CONFIDENCE_THRESHOLD:
            reliable.append((lay.value_col.x_min, lay.value_col.x_max))
    prior = _median_col(reliable) if reliable else None

    lines: list[GeoLine] = []
    out_rows: list[GeoRow] = []
    seen: list[tuple[float, float]] = []
    layouts = []
    for pno, (geo, rows) in enumerate(pages, start=1):
        bands = page_bands[pno - 1]
        layout, extra = _resolve_layout(rows, geo, prior, seen, bands)
        layouts.append({"page": pno, "value_col": [layout.value_col.x_min, layout.value_col.x_max] if layout else None,
                        "analyte_col": [layout.analyte_col.x_min, layout.analyte_col.x_max]
                        if layout and layout.analyte_col else None,
                        "unit_col": [layout.unit_col.x_min, layout.unit_col.x_max]
                        if layout and layout.unit_col else None,
                        "low_confidence": bool(layout and layout.low_confidence),
                        "used_prior": bool(layout and layout.used_prior),
                        "historical_bands": [[round(lo, 1), round(hi, 1)] for _, lo, hi in bands if lo <= hi]})
        parsed = [_infer_row(row, layout, extra, _bands_for(bands, min(w.y0 for w in row)) if row else [])
                  for row in rows]
        _retitle(rows, parsed, layout, geo)
        for li, row in enumerate(rows):
            line_id = f"p{pno}-l{li}"
            gw = [GeoWord(w.text, w.x0, w.y0, w.x1, w.y1) for w in row]
            lines.append(GeoLine(line_id=line_id, page=pno, y=(min(w.y0 for w in row) + max(w.y1 for w in row)) / 2,
                                 words=gw, text=" ".join(w.text for w in row), layout_text=_layout_text(row)))
            p = parsed[li]
            out_rows.append(GeoRow(row_id=f"r{len(out_rows) + 1}", row_type=p.row_type, analyte=p.analyte,
                                   value=p.value, unit=p.unit, reference_range=p.range, confidence=p.confidence,
                                   uncertain=p.uncertain, line_ids=[line_id], emitted=p.row_type == "analyte",
                                   extra={"historical": p.historical} if p.historical else {}))
    return GeoDocument(reader_id=READER_ID, reader_version=READER_VERSION, n_pages=len(pages), lines=lines,
                       rows=out_rows, has_text_layer=any(rows for _, rows in pages),
                       diagnostics={"layouts": layouts, "value_prior": list(prior) if prior else None})


def legacy_rows(doc: GeoDocument) -> list[dict]:
    """Emitted rows in the flat dictionary format of the original parser (for equivalence checks)."""
    out = []
    for r in doc.rows:
        if not r.emitted:
            continue
        pure, embedded_unit = _parse_value_str(r.value or "")
        try:
            num = float(pure.replace(",", "."))
        except ValueError:
            num = None
        out.append({"nome": r.analyte, "valore_raw": r.value or None, "valore_num": num,
                    "unita": r.unit or embedded_unit, "riferimento_raw": r.reference_range, "note": "",
                    "confidence": r.confidence, "_uncertain": r.uncertain, "extra": None})
    return out
