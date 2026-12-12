"""Data types of the geometric text-layer reader (``geo-reader-1``).

The reader turns the native text layer of a PDF into reconstructed text lines (with word positions) and
candidate table rows (analyte, value, unit, reference range as printed). It never uses a model, a ground
truth or a clinical catalogue. Every row keeps the ids of the text lines it was built from, so later
stages can check each field against the printed text.
"""

from __future__ import annotations

from dataclasses import dataclass, field

READER_ID = "geo-reader-1"


@dataclass(frozen=True)
class GeoWord:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class GeoLine:
    """One visual text line (words clustered by vertical position) on one page."""

    line_id: str                 # "p{page}-l{index}", page 1-based, index 0-based in reading order
    page: int                    # 1-based
    y: float                     # vertical centre, PDF points from the top of the page
    words: list[GeoWord]
    text: str                    # words in x order joined by single spaces
    layout_text: str             # column-preserving rendering (x position -> character column)


@dataclass
class GeoRow:
    """One row as classified by the reader. Field strings are exactly as printed (no normalisation)."""

    row_id: str                  # "r{n}", 1-based, document order
    row_type: str                # "analyte" | "header" | "section_title" | "footer" | "noise"
    analyte: str | None
    value: str | None
    unit: str | None
    reference_range: str | None
    confidence: float | None
    uncertain: bool
    line_ids: list[str]
    emitted: bool                # True for the rows the reader returns as results (the C-geo row set)
    extra: dict = field(default_factory=dict)


@dataclass
class GeoDocument:
    reader_id: str
    reader_version: str
    n_pages: int
    lines: list[GeoLine]
    rows: list[GeoRow]
    has_text_layer: bool
    diagnostics: dict = field(default_factory=dict)

    def line(self, line_id: str) -> GeoLine | None:
        for ln in self.lines:
            if ln.line_id == line_id:
                return ln
        return None
