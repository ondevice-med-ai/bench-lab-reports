from threading import Lock

from omai.geo.types import GeoDocument, GeoLine, GeoRow, GeoWord
from omai.hybrid import pipeline
from omai.hybrid.continuations import attach_wrapped_ranges
from omai.hybrid.mapper import map_document


def document(offset, second_range_x):
    lines = []
    geo_rows = []

    for i, name in enumerate(("Analyte A", "Analyte B")):
        y = 40 + i * 27
        anchor_id, interval_id = f"p1-l{i * 2}", f"p1-l{i * 2 + 1}"
        anchor_words = [
            GeoWord("Analyte", offset, y - 5, offset + 32, y + 5),
            GeoWord(name[-1], offset + 35, y - 5, offset + 44, y + 5),
            GeoWord("4.2", offset + 90, y - 5, offset + 105, y + 5),
            GeoWord("mmol/L", offset + 130, y - 5, offset + 163, y + 5),
        ]
        x = offset + (200 if i == 0 else second_range_x)
        interval = GeoWord("3.5–5.0", x, y + 6, x + 36, y + 16)
        lines.append(GeoLine(anchor_id, 1, y, anchor_words, f"{name} 4.2 mmol/L", ""))
        lines.append(GeoLine(interval_id, 1, y + 11, [interval], interval.text, ""))
        geo_rows.append(GeoRow(f"r{i}", "analyte", name, "4.2", "mmol/L", None,
                               1, False, [anchor_id], True))
    return GeoDocument("geo-reader-1", "test", 1, lines, geo_rows, True)


def test_same_pattern_works_with_shifted_columns():
    for offset in (25, 115):
        doc = document(offset, 203)
        adjusted, trace = attach_wrapped_ranges(doc, map_document(doc))
        assert [row.reference_range for row in adjusted] == ["3.5–5.0", "3.5–5.0"]
        assert [row.line_ids for row in adjusted] == [["p1-l0", "p1-l1"], ["p1-l2", "p1-l3"]]
        assert len(trace) == 2


def test_isolated_or_displaced_interval_abstains():
    doc = document(25, 240)
    first = map_document(doc)
    assert attach_wrapped_ranges(doc, first) == (first, [])



def test_reader_lock_released_before_reviewer(monkeypatch, tmp_path):
    lock = Lock()

    def read(_):
        assert lock.locked()
        return document(25, 203)

    def review(_):
        assert not lock.locked()
        return {"status": "ok", "finish_reason": "stop", "raw_output": '{"edits":[]}'}

    monkeypatch.setattr(pipeline, "read_pdf", read)
    _, trace, timing = pipeline.run_document(tmp_path / "fake.pdf", "always", "", review,
                                             wrapped_ranges=True, reader_lock=lock)
    assert len(trace["range_attachments"]) == 2
    assert timing["n_requests"] == 1



def test_timestamp_stays_in_review_after_narrowing(monkeypatch, tmp_path):
    doc = document(25, 203)
    meta = GeoWord("Collected", 25, 5, 65, 15)
    date = GeoWord("2026-01-18", 85, 5, 135, 15)
    clock = GeoWord("10:42", 160, 5, 180, 15)
    header = GeoWord("Result", 25, 15, 55, 25)
    doc.lines[:0] = [
        GeoLine("p1-meta", 1, 10, [meta, date, clock], "Collected 2026-01-18 10:42", ""),
        GeoLine("p1-head", 1, 20, [header], "Result", ""),
    ]
    doc.rows[:0] = [
        GeoRow("meta", "analyte", "Collected 2026-01-18", "10:42", None, None,
               1, False, ["p1-meta"], True),
        GeoRow("header", "header", "Result", None, None, None, 1, False, ["p1-head"], False),
    ]
    monkeypatch.setattr(pipeline, "read_pdf", lambda _: doc)
    _, trace, timing = pipeline.run_document(tmp_path / "fake.pdf", "on_demand", None, None,
                                             wrapped_ranges=True)
    by_row = {o["row_id"]: o for o in trace["outcomes"]}
    assert timing["n_requests"] == 0
    assert by_row["meta"]["needs_review"]
    assert by_row["meta"]["signals_after"] == ["preface_timestamp"]
    assert not by_row["r0"]["needs_review"]



def test_row_provenance_follows_output_order(monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "read_pdf", lambda _: document(25, 203))
    output, trace, _ = pipeline.run_document(tmp_path / "fake.pdf", "none", None, None,
                                             wrapped_ranges=True, row_provenance=True)
    assert [r["line_ids"] for r in trace["output_rows"]] == [["p1-l0", "p1-l1"], ["p1-l2", "p1-l3"]]
    assert len(trace["output_rows"]) == len(output["results"])
    _, plain, _ = pipeline.run_document(tmp_path / "fake.pdf", "none", None, None, wrapped_ranges=True)
    assert "output_rows" not in plain
