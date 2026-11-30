from __future__ import annotations

import argparse
import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

from gullak.pipeline.contracts import ExtractedLine, ExtractedPage, PhotoKind
from gullak.pipeline.extract import DEFAULT_VISION_MODEL, GeminiVisionExtractor
from gullak.pipeline.matching import ItemMatcher, convert_to_base_unit, normalize_text
from gullak.pipeline.validate import validate_page

MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


@dataclass
class PageScore:
    page: int
    native_digits: bool
    lines_true: int
    lines_read: int
    lines_missed: int
    lines_extra: int
    item_ok: int = 0
    qty_ok: int = 0
    amount_ok: int = 0
    line_ok: int = 0
    date_ok: bool = False
    total_ok: bool = False
    passed_gates: bool = False
    auto_processed: bool = False
    silent_error: bool = False
    issues: list[str] = field(default_factory=list)


def align(truth_names: list[str], read_names: list[str]) -> list[tuple[int, int]]:
    pairs = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(a=truth_names, b=read_names, autojunk=False).get_opcodes():
        if tag in ("equal", "replace"):
            pairs += list(zip(range(i1, i2), range(j1, j2)))
    return pairs


def score_page(truth: dict, page: ExtractedPage, matcher: ItemMatcher) -> PageScore:
    t_lines, r_lines = truth["lines"], page.lines
    validation = validate_page(page)
    norm_lines = validation.normalized_page.lines
    matched = matcher.match_page(norm_lines)
    pairs = align([normalize_text(t["name_hi"]) for t in t_lines], [normalize_text(l.item_name) for l in norm_lines])
    s = PageScore(page=truth["page"], native_digits=truth["native_digits"], lines_true=len(t_lines), lines_read=len(r_lines),
                  lines_missed=len(t_lines) - len(pairs), lines_extra=len(r_lines) - len(pairs))
    for ti, ri in pairs:
        t, line, m = t_lines[ti], norm_lines[ri], matched[ri]
        item = m.item_id == t["item_id"]
        qty_base, _ = convert_to_base_unit(line.qty, line.unit, t["unit"])
        qty = abs(qty_base - float(t["qty"])) < 1e-3
        amount = abs(line.amount - float(t["amount"])) < 0.5
        s.item_ok += item
        s.qty_ok += qty
        s.amount_ok += amount
        s.line_ok += item and qty and amount
    s.date_ok = page.page_date == date.fromisoformat(truth["date"])
    s.total_ok = page.written_total is not None and abs(page.written_total - float(truth["total"])) < 0.5
    s.passed_gates = validation.passed
    s.auto_processed = validation.passed and not any(m.needs_confirm for m in matched)
    s.silent_error = s.auto_processed and (s.line_ok < s.lines_true or s.lines_extra > 0)
    s.issues = sorted({i.code for i in validation.issues})
    return s


def summarize(scores: list[PageScore]) -> dict:
    lines = sum(s.lines_true for s in scores) or 1
    pages = len(scores) or 1
    pct = lambda n, d: round(100.0 * n / d, 1)
    out = {
        "pages": len(scores),
        "lines": sum(s.lines_true for s in scores),
        "line_accuracy_pct": pct(sum(s.line_ok for s in scores), lines),
        "item_accuracy_pct": pct(sum(s.item_ok for s in scores), lines),
        "qty_accuracy_pct": pct(sum(s.qty_ok for s in scores), lines),
        "amount_accuracy_pct": pct(sum(s.amount_ok for s in scores), lines),
        "lines_missed": sum(s.lines_missed for s in scores),
        "lines_extra": sum(s.lines_extra for s in scores),
        "page_total_read_pct": pct(sum(s.total_ok for s in scores), pages),
        "page_date_read_pct": pct(sum(s.date_ok for s in scores), pages),
        "pages_auto_processed_pct": pct(sum(s.auto_processed for s in scores), pages),
        "pages_sent_to_review_pct": pct(sum(not s.auto_processed for s in scores), pages),
        "silent_error_pages": sum(s.silent_error for s in scores),
    }
    for flag, name in ((True, "native_digit_pages"), (False, "ascii_digit_pages")):
        sub = [s for s in scores if s.native_digits == flag]
        n = sum(s.lines_true for s in sub)
        out[name] = {"pages": len(sub), "line_accuracy_pct": pct(sum(s.line_ok for s in sub), n) if n else None}
    return out


def photo_pages(photos: Path) -> dict[int, Path]:
    found = {}
    for p in sorted(photos.iterdir()):
        stem = p.stem.lower()
        if p.suffix.lower() in MIME and stem.startswith("page_") and stem[5:].isdigit():
            found[int(stem[5:])] = p
    return found


def run(photos: Path, truth_path: Path, extractor: GeminiVisionExtractor, matcher: ItemMatcher | None = None) -> dict:
    truth = {p["page"]: p for p in json.loads(truth_path.read_text(encoding="utf-8"))}
    matcher = matcher or ItemMatcher.from_reference_csv()
    scores, errors, skipped = [], [], []
    for num, path in photo_pages(photos).items():
        if num not in truth:
            skipped.append(path.name)
            continue
        data = path.read_bytes()
        try:
            page = extractor.extract_page(data, hashlib.sha256(data).hexdigest(), "bench", PhotoKind.SALES, MIME[path.suffix.lower()])
            scores.append(score_page(truth[num], page, matcher))
        except Exception as e:
            errors.append({"page": num, "error": f"{type(e).__name__}: {e}"[:300]})
    return {"model": extractor.model, "summary": summarize(scores), "pages": [asdict(s) for s in scores], "errors": errors, "skipped": skipped}


def to_markdown(report: dict) -> str:
    s = report["summary"]
    rows = [
        ("Pages scored", s["pages"]), ("Lines", s["lines"]),
        ("Lines fully correct (item + qty + amount)", f"{s['line_accuracy_pct']}%"),
        ("Item correct", f"{s['item_accuracy_pct']}%"), ("Quantity correct", f"{s['qty_accuracy_pct']}%"),
        ("Amount correct", f"{s['amount_accuracy_pct']}%"), ("Lines missed / extra", f"{s['lines_missed']} / {s['lines_extra']}"),
        ("Page total read correctly", f"{s['page_total_read_pct']}%"), ("Page date read correctly", f"{s['page_date_read_pct']}%"),
        ("Pages processed without review", f"{s['pages_auto_processed_pct']}%"),
        ("Pages with errors that passed all checks", s["silent_error_pages"]),
    ]
    head = f"# Handwriting benchmark\n\nModel: `{report['model']}`\n\n| Metric | Value |\n| --- | --- |\n"
    body = "".join(f"| {k} | {v} |\n" for k, v in rows)
    pages = "\n| Page | Native digits | Lines | Correct | Missed | Extra | Total | Auto | Issues |\n| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
    pages += "".join(f"| {p['page']} | {'yes' if p['native_digits'] else 'no'} | {p['lines_true']} | {p['line_ok']} | {p['lines_missed']} | "
                     f"{p['lines_extra']} | {'ok' if p['total_ok'] else 'wrong'} | {'yes' if p['auto_processed'] else 'review'} | "
                     f"{', '.join(p['issues']) or '-'} |\n" for p in report["pages"])
    errs = "".join(f"- page {e['page']}: {e['error']}\n" for e in report["errors"])
    return head + body + pages + (f"\n## Errors\n\n{errs}" if errs else "")


def main() -> None:
    p = argparse.ArgumentParser(description="Score Gemini Vision on handwritten register photos against truth.json")
    p.add_argument("--photos", type=Path, default=Path("data/photos"))
    p.add_argument("--truth", type=Path, default=Path("data/handwriting_kit/truth.json"))
    p.add_argument("--model", default=os.getenv("GULLAK_VISION_MODEL", DEFAULT_VISION_MODEL))
    p.add_argument("--cache", type=Path, default=Path("data/bench/ocr_cache"))
    p.add_argument("--out", type=Path, default=Path("data/bench"))
    a = p.parse_args()
    report = run(a.photos, a.truth, GeminiVisionExtractor(model=a.model, cache_dir=a.cache))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "handwriting_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    (a.out / "handwriting_report.md").write_text(to_markdown(report), encoding="utf-8")
    print(json.dumps(report["summary"], indent=1))
    if report["errors"]:
        print(f"{len(report['errors'])} pages failed; see {a.out / 'handwriting_report.md'}")


if __name__ == "__main__":
    main()
