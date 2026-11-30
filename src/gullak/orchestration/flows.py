from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from prefect import flow, get_run_logger, task

from gullak.pipeline.contracts import ExtractedPage
from gullak.pipeline.store import GullakStore


def process_pages(store: GullakStore, pages: list[ExtractedPage]) -> list[dict[str, Any]]:
    """Process extracted pages idempotently (skips already-processed image hashes)."""
    results = []
    for page in pages:
        raw_key = f"{page.shop_id}:{page.image_hash}"
        existing = store.raw_images.get(raw_key)
        if existing and existing.status == "processed":
            results.append({"image_hash": page.image_hash, "status": "already_processed"})
            continue
        result = store.process_extracted_page(page)
        results.append(result)
        # Ensure raw image status is recorded to prevent double‑processing on rerun
        raw_key = f"{page.shop_id}:{page.image_hash}"
        if raw_key not in store.raw_images:
            # Minimal RawImageRecord placeholder (status processed). Other fields are optional for idempotency check.
            from gullak.pipeline.contracts import RawImageRecord
            store.raw_images[raw_key] = RawImageRecord(
                image_hash=page.image_hash,
                shop_id=page.shop_id,
                kind=page.kind,
                uploaded_at=page.uploaded_at if hasattr(page, "uploaded_at") else __import__('datetime').datetime.now(__import__('datetime').timezone.utc),
                status="processed",
                file_path="",
            )
    return results


@task(retries=2, retry_delay_seconds=5)
def process_pages_task(store: GullakStore, pages: list[ExtractedPage]) -> list[dict[str, Any]]:
    return process_pages(store=store, pages=pages)


@task
def compute_daily_summary_task(
    store: GullakStore,
    shop_id: str,
    target_date: date,
) -> dict[str, Any]:
    """Compute daily profit mart and localized restock advice for a shop and date."""
    return store.get_daily_summary(shop_id=shop_id, target_date=target_date)


def run_nightly_shop(
    store: GullakStore,
    shop_id: str,
    target_date: date,
    pages: list[ExtractedPage] | None = None,
) -> dict[str, Any]:
    processed = process_pages(store, pages or [])
    summary = store.get_daily_summary(shop_id=shop_id, target_date=target_date)
    return {"processed": processed, "summary": summary}


def run_backfill(
    store: GullakStore,
    shop_id: str,
    start_date: date,
    end_date: date,
    pages_by_date: dict[date, list[ExtractedPage]] | None = None,
) -> list[dict[str, Any]]:
    pages_by_date = pages_by_date or {}
    outputs = []
    cur = start_date
    while cur <= end_date:
        outputs.append(
            run_nightly_shop(
                store=store,
                shop_id=shop_id,
                target_date=cur,
                pages=pages_by_date.get(cur, []),
            )
        )
        cur += timedelta(days=1)
    return outputs


@flow(name="gullak-nightly-shop-pipeline")
def nightly_shop_pipeline(
    store: GullakStore,
    shop_id: str,
    target_date: date,
    pages: list[ExtractedPage] | None = None,
) -> dict[str, Any]:
    """Idempotent nightly flow for a single shop and date."""
    logger = get_run_logger()
    processed = process_pages_task(store, pages or [])
    summary = compute_daily_summary_task(store, shop_id=shop_id, target_date=target_date)
    logger.info(
        "Shop %s on %s: sales=%.2f profit=%.2f pages=%d",
        shop_id,
        target_date.isoformat(),
        summary["sales"],
        summary["profit"],
        len(processed),
    )
    return {"processed": processed, "summary": summary}


@flow(name="gullak-backfill-pipeline")
def backfill_pipeline(
    store: GullakStore,
    shop_id: str,
    start_date: date,
    end_date: date,
    pages_by_date: dict[date, list[ExtractedPage]] | None = None,
) -> list[dict[str, Any]]:
    """Safe date-range backfill: rerunning any day produces identical totals."""
    pages_by_date = pages_by_date or {}
    outputs = []
    cur = start_date
    while cur <= end_date:
        outputs.append(
            nightly_shop_pipeline(
                store=store,
                shop_id=shop_id,
                target_date=cur,
                pages=pages_by_date.get(cur, []),
            )
        )
        cur += timedelta(days=1)
    return outputs
