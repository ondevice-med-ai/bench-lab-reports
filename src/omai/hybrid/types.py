"""Shared data types of the hybrid pipeline D (reader -> mapper -> checks -> routing -> refiner -> merge)."""

from __future__ import annotations

from dataclasses import dataclass, field

FIELDS = ("analyte", "value", "unit", "reference_range", "flag")

# Row-level signal codes emitted by checks-1 (see experiments/EXP-001/D-DESIGN.md, section 4).
S1_FLAG_RESIDUE = "S1_flag_residue"
S2_RANGE_UNPARSEABLE = "S2_range_unparseable"
S3_UNIT_INVALID = "S3_unit_invalid"
S4_VALUE_SHAPE = "S4_value_shape"
S5_UNCONSUMED_TOKENS = "S5_unconsumed_tokens"
S6_NON_RESULT = "S6_non_result"
S7_COVERAGE = "S7_coverage"
S8_DUPLICATE_NAME = "S8_duplicate_name"
ROW_SIGNALS = (S1_FLAG_RESIDUE, S2_RANGE_UNPARSEABLE, S3_UNIT_INVALID, S4_VALUE_SHAPE, S5_UNCONSUMED_TOKENS,
               S6_NON_RESULT, S7_COVERAGE, S8_DUPLICATE_NAME)
# Document-level signal.
SD_DOCUMENT = "SD_document"


@dataclass
class Signal:
    code: str
    row_id: str | None           # None for document-level signals and for uncovered lines
    detail: str                  # short machine-readable reason, never report content beyond the row itself
    line_ids: list[str] = field(default_factory=list)


@dataclass
class CandidateRow:
    """A row of the first (deterministic) extraction, in extraction-1 field names."""

    row_id: str
    panel: str | None
    analyte: str | None
    value: str | None
    unit: str | None
    reference_range: str | None
    flag: str | None
    comment: str | None
    line_ids: list[str]
    mapping_notes: list[str] = field(default_factory=list)   # e.g. "flag_from_range_prefix"
    ignored_tokens: list[dict] = field(default_factory=list)  # {text, x0} under a historical column (never a field)

    def fields(self) -> dict:
        return {"analyte": self.analyte, "value": self.value, "unit": self.unit,
                "reference_range": self.reference_range, "flag": self.flag}


@dataclass
class Edit:
    """One edit proposed by the refiner (contract d-delta-1)."""

    action: str                  # "replace" | "drop" | "add"
    row_id: str | None           # required for replace/drop, null for add
    fields: dict                 # extraction-1 field names -> printed string or None
    evidence_line_ids: list[str]


@dataclass
class RowOutcome:
    """Final status of one output row (or of a dropped / rejected candidate)."""

    row_id: str                  # candidate row id, or "a{n}" for added rows
    status: str                  # kept | repaired | conflict | unresolved | added | dropped (added: always reviewed)
    signals_before: list[str]
    signals_after: list[str]
    alternative: dict | None = None        # for conflicts: the refiner's reading, kept next to the original
    rejected_edits: list[dict] = field(default_factory=list)   # edits refused by merge-1, with reason

    @property
    def needs_review(self) -> bool:
        return self.status in ("conflict", "unresolved", "added")
