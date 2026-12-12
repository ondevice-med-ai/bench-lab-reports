"""Tests of the deterministic stages of pipeline D: spans, checks, routing, refiner I/O, merge rules.

Fixtures are small synthetic text lines run through the real checks (``run_checks``), not mocked signals.
"""

from __future__ import annotations

import json

from omai.geo.types import GeoDocument, GeoLine, GeoRow, GeoWord
from omai.hybrid import spans, vocab
from omai.hybrid.checks import run_checks, unconsumed_tokens
from omai.hybrid.merge import merge, outcome_dict
from omai.hybrid.refine import parse_edits, render_input
from omai.hybrid.route import decide
from omai.hybrid.types import CandidateRow, Edit


def _line(i: int, cells: list[str], page: int = 1) -> GeoLine:
    """A text line whose cells sit at fixed columns (name 40, value 220, unit 330, range 420, extra 500)."""
    xs = [40.0, 220.0, 330.0, 420.0, 500.0]
    words = []
    for x, cell in zip(xs, cells, strict=False):
        cx = x
        for tok in cell.split():
            words.append(GeoWord(tok, cx, 100.0 + 12 * i, cx + 5.0 * len(tok), 110.0 + 12 * i))
            cx += 5.0 * len(tok) + 3.0
    return GeoLine(f"p{page}-l{i}", page, 105.0 + 12 * i, words, " ".join(w.text for w in words),
                   " ".join(cells))


def _doc(lines: list[GeoLine]) -> GeoDocument:
    rows = [GeoRow(f"r{i + 1}", "analyte", None, None, None, None, None, False, [ln.line_id], True)
            for i, ln in enumerate(lines)]
    return GeoDocument("geo-reader-1", "test", max(ln.page for ln in lines), lines, rows, True)


def _row(i, analyte, value, unit=None, rng=None, flag=None, panel=None) -> CandidateRow:
    return CandidateRow(f"r{i + 1}", panel, analyte, value, unit, rng, flag, None, [f"p1-l{i}"])


def _edit(action, row_id, lines, analyte=None, value=None, unit=None, rng=None, flag=None) -> Edit:
    return Edit(action, row_id, {"analyte": analyte, "value": value, "unit": unit, "reference_range": rng,
                                 "flag": flag}, lines)


def _fixture():
    lines = [_line(0, ["Glucose", "95", "mg/dL", "70 - 110"]),
             _line(1, ["Sodium", "140", "mmol/L", "from 135 to 145"]),
             _line(2, ["Results should be interpreted with clinical findings."]),
             _line(3, ["Potassium", "4.1", "mmol/L", "3.5-5.0"])]
    doc = _doc(lines)
    rows = [_row(0, "Glucose", "95", "mg/dL", "70 - 110"), _row(1, "Sodium", "140", "mmol/L", "from 135"),
            _row(2, "Results should be", "interpreted", None, "with clinical findings."),
            _row(3, "Potassium", "4.1", "mmol/L", "3.5-5.0")]
    sig, extra = run_checks(doc, rows)
    return doc, rows, sig, extra


# ----------------------------------------------------------------------------------------------- spans

def test_spans_whole_tokens_only_and_order():
    toks = spans.tokens_of(_doc([_line(0, ["Test 12", "12", "mg/dL"])]), ["p1-l0"])
    assert spans.assign({"analyte": "Test", "value": "2"}, toks) is None          # "2" is not printed in "12"
    assert spans.assign({"analyte": "Test 12", "value": "12", "unit": "mg/dL"}, toks) is not None
    qual = spans.tokens_of(_doc([_line(0, ["Marker", "Negative", "", "Positive"])]), ["p1-l0"])
    assert spans.assign({"analyte": "Marker", "value": "Positive", "reference_range": "Negative"}, qual) is None
    far = spans.tokens_of(_doc([_line(0, ["X", "1", "", "2"])]), ["p1-l0"])
    assert spans.assign({"analyte": "X", "value": "12"}, far) is None              # no gluing across cells


def test_unconsumed_tokens_counts_multiplicity_and_ignores_history():
    doc = _doc([_line(0, ["Hemoglobin", "13.5", "g/dL", "13.5-17.0", "H"])])
    row = _row(0, "Hemoglobin", "13.5", "g/dL", "13.5-17.0")                      # flag H dropped
    assert unconsumed_tokens(row, doc) == ["H"]
    hist = _doc([_line(0, ["WBC", "9.0", "x10E9/L", "4.0-11.0", "9.4"])])
    r = _row(0, "WBC", "9.0", "x10E9/L", "4.0-11.0")
    assert unconsumed_tokens(r, hist) == ["9.4"]
    w = hist.lines[0].words[-1]
    hist.rows[0].extra = {"historical": [{"text": "9.4", "x0": round(w.x0, 2)}]}
    assert unconsumed_tokens(r, hist) == []
    # a historical token is never part of a field, even when the reading would align
    toks = spans.tokens_of(hist, ["p1-l0"])
    assert spans.assign({"analyte": "WBC", "value": "9.4"}, toks) is None


# ----------------------------------------------------------------------------------------------- checks

def test_checks_on_real_fixture():
    doc, rows, sig, _ = _fixture()
    codes = {rid: {s.code for s in ss} for rid, ss in sig.items()}
    assert codes["r1"] == set() and codes["r4"] == set()
    assert "S2_range_unparseable" in codes["r2"]                                   # "from 135" is truncated
    assert "S6_non_result" in codes["r3"]


def test_vocab_grammars():
    assert vocab.is_valid_range("from 135 to 145") and vocab.is_valid_range("fino a 40")
    assert not vocab.is_valid_range("from 135") and not vocab.is_valid_range("135 to")
    assert vocab.qualitative_split("Dark", "Yellow") and vocab.qualitative_split("Not", "Detected")
    assert not vocab.qualitative_split("1+", "Negative")
    assert all(vocab.is_flag_text(t) for t in ("H", "L*", "Critical Low", "< * >", "↑", "(H)", "**", "A"))
    assert not any(vocab.is_flag_text(t) for t in ("FL", "10*3", "mg/dL", "-", "<", ">"))


def test_sd_for_page_without_rows():
    lines = [_line(0, ["Glucose", "95", "mg/dL", "70-110"])] + \
            [_line(i, [f"Test{i}", f"{i}.5", "mg/dL", "1-9"], page=2) for i in range(1, 5)]
    doc = _doc(lines)
    rows = [_row(0, "Glucose", "95", "mg/dL", "70-110")]
    _, extra = run_checks(doc, rows)
    assert any(s.code == "SD_document" and "p2" in s.detail for s in extra)


# ----------------------------------------------------------------------------------------------- routing / I/O

def test_route_and_render():
    doc, rows, sig, extra = _fixture()
    assert not decide("none", rows, sig, extra, doc).call
    assert decide("always", rows, sig, extra, doc).scope == "document"
    d = decide("on_demand", rows, sig, extra, doc)
    assert d.scope == "targeted" and d.row_ids == ["r2", "r3"]
    text = render_input(doc, rows, sig, d)
    assert '"row_id": "r1", "editable": false' in text and '"row_id": "r2", "editable": true' in text
    assert "p1-l1 [r2] |" in text and '"reference_range": "from 135"' in text


def test_parse_edits_no_repair():
    ok = json.dumps({"edits": [{"action": "drop", "row_id": "r3", "evidence_line_ids": ["p1-l2"], "analyte": None,
                                "value": None, "unit": None, "reference_range": None, "flag": None}]})
    edits, err = parse_edits(ok)
    assert err is None and edits[0].action == "drop"
    assert parse_edits('{"edits": [') == (None, "invalid_json")
    assert parse_edits('{"edits": [{"action": "merge"}]}') == (None, "schema_invalid")
    assert parse_edits('{"edits": [], "edits": []}') == (None, "duplicate_key")
    assert parse_edits(None) == (None, "no_output")


# ----------------------------------------------------------------------------------------------- merge

def test_repair_with_printed_tokens_only():
    doc, rows, sig, _ = _fixture()
    good = _edit("replace", "r2", ["p1-l1"], "Sodium", "140", "mmol/L", "from 135 to 145")
    out, outcomes, _ = merge(doc, rows, sig, [good])
    assert outcomes[1].status == "repaired" and out[1].reference_range == "from 135 to 145"
    bad = _edit("replace", "r2", ["p1-l1"], "Sodium", "141", "mmol/L", "from 135 to 145")
    _, outcomes, rej = merge(doc, rows, sig, [bad])
    assert outcomes[1].status == "unresolved" and rej[0]["reason"] == "field_not_printed"


def test_unflagged_rows_never_rewritten_and_foreign_lines_refused():
    doc, rows, sig, _ = _fixture()
    _, outcomes, _ = merge(doc, rows, sig, [_edit("replace", "r1", ["p1-l0"], "Glucose", "95", None, "70 - 110")])
    assert outcomes[0].status == "conflict" and outcomes[0].needs_review
    steal = _edit("replace", "r2", ["p1-l1", "p1-l3"], "Sodium", "4.1", "mmol/L", "3.5-5.0")
    _, outcomes, rej = merge(doc, rows, sig, [steal])
    assert outcomes[1].status == "unresolved" and rej[0]["reason"] == "foreign_line"
    hidden = _edit("replace", "r2", ["p1-l1"], "Sodium", "140", "mmol/L", "from 135 to 145")
    _, outcomes, rej = merge(doc, rows, sig, [hidden], ["r2"], ["p1-l0"])
    assert rej[0]["reason"] == "line_not_shown"


def test_drop_rules():
    doc, rows, sig, _ = _fixture()
    out, outcomes, _ = merge(doc, rows, sig, [_edit("drop", "r3", ["p1-l2"])])
    assert outcomes[2].status == "dropped" and len(out) == 3
    _, outcomes, rej = merge(doc, rows, sig, [_edit("drop", "r3", ["p9-l9"])])
    assert outcomes[2].status == "unresolved" and rej[0]["reason"] == "unknown_evidence_line"
    _, outcomes, rej = merge(doc, rows, sig, [_edit("drop", "r2", ["p1-l1"])])
    assert outcomes[1].status == "unresolved" and rej[0]["reason"] == "drop_without_strong_S6"
    _, _, rej = merge(doc, rows, sig, [_edit("drop", "r3", ["p1-l2"], analyte="x")])
    assert rej[0]["reason"] == "fields_on_drop"


def test_add_only_on_free_lines_and_always_reviewed():
    lines = [_line(0, ["Glucose", "95", "mg/dL"]), _line(1, ["Urea", "30", "mg/dL"]), _line(2, ["Page 1 of 2"])]
    doc = _doc(lines)
    rows = [_row(0, "Glucose", "95", "mg/dL")]
    sig, _ = run_checks(doc, rows)
    out, outcomes, rej = merge(doc, rows, sig, [_edit("add", None, ["p1-l1"], "Urea", "30", "mg/dL"),
                                                _edit("add", None, ["p1-l0", "p1-l2"], "Glucose", "95", "mg/dL")])
    assert [r.analyte for r in out] == ["Glucose", "Urea"]
    assert outcomes[1].status == "added" and outcomes[1].needs_review
    assert rej[0]["reason"] == "line_owned"
    _, _, rej = merge(doc, rows, sig, [_edit("add", None, ["p1-l1", "p1-l2"], "Urea", "30", "mg/dL")])
    assert rej[0]["reason"] == "padding_line"


def test_competing_edits_and_failure():
    doc, rows, sig, _ = _fixture()
    e1 = _edit("replace", "r2", ["p1-l1"], "Sodium", "140", "mmol/L", "from 135 to 145")
    e2 = _edit("drop", "r2", ["p1-l1"])
    _, outcomes, rej = merge(doc, rows, sig, [e1, e2])
    assert outcomes[1].status == "unresolved" and {r["reason"] for r in rej} == {"multiple_edits_same_row"}
    _, outcomes, _ = merge(doc, rows, sig, None)
    assert [o.status for o in outcomes] == ["kept", "unresolved", "unresolved", "kept"]


def test_partial_repair_stays_unresolved():
    doc, rows, sig, _ = _fixture()
    partial = _edit("replace", "r3", ["p1-l2"], "Results", "should", None, "be interpreted")
    _, outcomes, rej = merge(doc, rows, sig, [partial])
    assert outcomes[2].status == "unresolved"
    assert any(r["reason"].startswith("signals_remaining") for r in rej)


def test_outcomes_align_with_output():
    doc, rows, sig, _ = _fixture()
    out, outcomes, _ = merge(doc, rows, sig, [_edit("drop", "r3", ["p1-l2"])])
    visible = [d for d in (outcome_dict(o) for o in outcomes) if d["in_output"]]
    assert [o["row_id"] for o in visible] == [r.row_id for r in out]


# ----------------------------------------------------------------------------------------------- second review

def test_drop_of_line_with_result_token_needs_review():
    lines = [_line(0, ["Glucose", "95", "mg/dL", "70-110"]),
             _line(1, ["Urine culture report", "Positive"]),
             _line(2, ["Samples are stored for seven days after the report is issued."])]
    doc = _doc(lines)
    rows = [_row(0, "Glucose", "95", "mg/dL", "70-110"), _row(1, "Urine culture report", "Positive"),
            _row(2, "Samples are stored for seven", "days", None, "after the report is issued.")]
    sig, _ = run_checks(doc, rows)
    out, outcomes, _ = merge(doc, rows, sig, [_edit("drop", "r2", ["p1-l1"]), _edit("drop", "r3", ["p1-l2"])])
    st = {o.row_id: o for o in outcomes}
    assert any(x.code == "S6_non_result" for x in sig["r2"])   # "report" is a non-result cue
    assert st["r2"].status == "unresolved" and st["r2"].needs_review   # but the line prints a result: review
    assert st["r2"].alternative == {"action": "drop"}
    assert st["r3"].status == "dropped"
    assert [r.analyte for r in out][:2] == ["Glucose", "Urine culture report"]


def test_withdrawn_repair_releases_its_line_for_an_add():
    lines = [_line(0, ["Sodium", "140", "mmol/L", "135"]),            # S2: range unparseable
             _line(1, ["Potassium", "4.1", "mmol/L", "3.5-5.0"])]
    doc = _doc(lines)
    doc.rows[1].row_type = "noise"
    rows = [_row(0, "Sodium", "140", "mmol/L", "135")]
    sig, _ = run_checks(doc, rows)
    assert sig["r1"]
    # the repair cites the free line but its range is still unparseable: it is withdrawn and releases p1-l1
    edits = [_edit("replace", "r1", ["p1-l0", "p1-l1"], "Sodium", "140", "mmol/L", "135"),
             _edit("add", None, ["p1-l1"], "Potassium", "4.1", "mmol/L", "3.5-5.0")]
    out, outcomes, rej = merge(doc, rows, sig, edits)
    st = {o.row_id: o.status for o in outcomes}
    assert st["r1"] == "unresolved"
    assert [r.analyte for r in out] == ["Sodium", "Potassium"]


def test_add_duplicating_an_output_name_is_rejected_and_order_follows_print():
    lines = [_line(0, ["Glucose", "95", "mg/dL", "70-110"]),
             _line(1, ["Glucose", "96", "mg/dL", "70-110"]),
             _line(2, ["Urea", "30", "mg/dL", "10-50"])]
    doc = _doc(lines)
    doc.rows[1].row_type = "noise"
    rows = [_row(0, "Glucose", "95", "mg/dL", "70-110"), _row(2, "Urea", "30", "mg/dL", "10-50")]
    sig, _ = run_checks(doc, rows)
    out, outcomes, rej = merge(doc, rows, sig, [_edit("add", None, ["p1-l1"], "Glucose", "96", "mg/dL", "70-110")])
    assert [r.analyte for r in out] == ["Glucose", "Urea"]
    assert any(x["reason"] == "add_duplicate_name" for x in rej)
    lines[1] = _line(1, ["Creatinine", "0.9", "mg/dL", "0.6-1.2"])
    doc = _doc(lines)
    doc.rows[1].row_type = "noise"
    sig, _ = run_checks(doc, rows)
    out, outcomes, _ = merge(doc, rows, sig, [_edit("add", None, ["p1-l1"], "Creatinine", "0.9", "mg/dL", "0.6-1.2")])
    assert [r.analyte for r in out] == ["Glucose", "Creatinine", "Urea"]


def test_fields_must_lie_on_one_block_of_lines():
    lines = [_line(0, ["Sodium", "140", "mmol/L", "135"]), _line(1, ["note"]),
             _line(2, ["", "", "", "135-145"])]
    doc = _doc(lines)
    for gr in doc.rows[1:]:
        gr.row_type = "noise"
    rows = [_row(0, "Sodium", "140", "mmol/L", "135")]
    sig, _ = run_checks(doc, rows)
    _, outcomes, rej = merge(doc, rows, sig, [_edit("replace", "r1", ["p1-l0", "p1-l2"], "Sodium", "140", "mmol/L",
                                                    "135-145")])
    assert outcomes[0].status == "unresolved"
    assert rej[0]["reason"] in ("fields_not_one_block", "field_not_printed")


def test_historical_band_ends_at_next_table_header():
    from omai.geo.reader import _bands_for, _historical_bands, _Word
    def w(t, x, y):
        return _Word(x, y, x + 30, y + 8, t)
    hdr1 = [w("Test", 40, 100), w("Result", 220, 100), w("Previous", 300, 100), w("Unit", 380, 100)]
    hdr2 = [w("Test", 40, 300), w("Result", 300, 300), w("Unit", 380, 300)]
    bands = _historical_bands([hdr1, hdr2])
    assert [b for b in _bands_for(bands, 200) if b[0] <= b[1]]          # under the first table: a band
    assert not [b for b in _bands_for(bands, 400) if b[0] <= b[1]]      # under the second: none


def test_all_d_modules_import():
    import importlib
    for m in ("omai.geo.reader", "omai.hybrid.mapper", "omai.hybrid.pipeline", "omai.hybrid.run_d"):
        importlib.import_module(m)
