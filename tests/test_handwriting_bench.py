import json
from types import SimpleNamespace

from gullak.benchmark.handwriting import align, run, to_markdown
from gullak.pipeline.extract import GeminiVisionExtractor

TRUTH = [{"page": 1, "date": "2026-01-05", "native_digits": True, "total": 205, "lines": [
    {"item_id": "atta", "name_hi": "आटा", "qty": 0.5, "unit": "kg", "text": "", "amount": 18},
    {"item_id": "milk", "name_hi": "दूध", "qty": 3.0, "unit": "pc", "text": "", "amount": 87},
    {"item_id": "rice", "name_hi": "चावल", "qty": 2.0, "unit": "kg", "text": "", "amount": 100}]}]


def payload(lines, total=205.0, day="2026-01-05"):
    return {"page_date": day, "written_total": total, "lines": [
        {"line_no": i, "text": n, "item_name": n, "qty": q, "unit": u, "amount": a, "confidence": 0.95}
        for i, (n, q, u, a) in enumerate(lines, 1)]}


class Client:
    def __init__(self, body):
        self.interactions = SimpleNamespace(create=lambda **kw: SimpleNamespace(output_text=json.dumps(body, ensure_ascii=False)))


def bench(tmp_path, body):
    (tmp_path / "truth.json").write_text(json.dumps(TRUTH, ensure_ascii=False), encoding="utf-8")
    photos = tmp_path / "photos"
    photos.mkdir(exist_ok=True)
    (photos / "page_01.jpg").write_bytes(b"photo")
    (photos / "notes.txt").write_text("x")
    return run(photos, tmp_path / "truth.json", GeminiVisionExtractor(client=Client(body)))


def test_perfect_reading_scores_100(tmp_path):
    r = bench(tmp_path, payload([("आटा", 500, "ग्राम", 18), ("दूध", 3, "पैकेट", 87), ("चावल", 2, "किलो", 100)]))
    s = r["summary"]
    assert s["line_accuracy_pct"] == s["qty_accuracy_pct"] == s["amount_accuracy_pct"] == 100.0
    assert s["page_total_read_pct"] == s["page_date_read_pct"] == s["pages_auto_processed_pct"] == 100.0
    assert s["silent_error_pages"] == 0 and r["errors"] == []
    assert s["native_digit_pages"] == {"pages": 1, "line_accuracy_pct": 100.0}


def test_missed_line_and_wrong_amount_are_counted(tmp_path):
    s = bench(tmp_path, payload([("आटा", 500, "ग्राम", 18), ("चावल", 2, "किलो", 10)]))["summary"]
    assert s["lines_missed"] == 1 and s["lines_extra"] == 0
    assert s["line_accuracy_pct"] == round(100 / 3, 1)
    assert s["pages_sent_to_review_pct"] == 100.0


def test_error_that_passes_checks_is_flagged_silent(tmp_path):
    s = bench(tmp_path, payload([("आटा", 500, "ग्राम", 18), ("दूध", 3, "पैकेट", 78), ("चावल", 2, "किलो", 100)], total=196.0))["summary"]
    assert s["pages_auto_processed_pct"] == 100.0
    assert s["silent_error_pages"] == 1
    assert s["page_total_read_pct"] == 0.0


def test_extraction_failure_is_reported(tmp_path):
    def boom(**kw):
        raise RuntimeError("quota exceeded")
    client = SimpleNamespace(interactions=SimpleNamespace(create=boom))
    (tmp_path / "truth.json").write_text(json.dumps(TRUTH, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "page_01.png").write_bytes(b"x")
    r = run(tmp_path, tmp_path / "truth.json", GeminiVisionExtractor(client=client))
    assert r["summary"]["pages"] == 0 and "quota exceeded" in r["errors"][0]["error"]
    assert "page 1: RuntimeError" in to_markdown(r)


def test_align_handles_missing_and_extra_lines():
    assert align(["a", "b", "c"], ["a", "c"]) == [(0, 0), (2, 1)]
    assert align(["a", "b"], ["a", "x", "b"]) == [(0, 0), (1, 2)]
