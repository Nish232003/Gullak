from fastapi.testclient import TestClient

from gullak.api.app import create_app


def run_day(client):
    client.post("/shops", json={"shop_id": "shop-a", "name": "A Store", "language": "hi"})
    up = client.post("/ingest/photo", data={"shop_id": "shop-a", "kind": "bill"}, files={"file": ("b.jpg", b"bill-bytes", "image/jpeg")}).json()
    bill = client.post("/ingest/extracted", json={"image_hash": up["image_hash"], "shop_id": "shop-a", "kind": "bill", "page_date": "2026-11-18",
                                                  "written_total": 800.0, "lines": [{"line_no": 1, "text": "चीनी 20 किलो 800", "item_name": "चीनी",
                                                                                     "qty": 20, "unit": "किलो", "amount": 800}]}).json()
    client.post(f"/bills/{bill['bill_id']}/approve", json={"lines": [{"line_no": 1, "item_id": "sugar", "qty": 20, "unit_cost": 40.0, "selling_price": 48.0}]})
    client.post("/ingest/extracted", json={"image_hash": "sales-1", "shop_id": "shop-a", "kind": "sales", "page_date": "2026-11-19", "written_total": 240.0,
                                           "lines": [{"line_no": 1, "text": "चीनी 5 किलो 240", "item_name": "चीनी", "qty": 5, "unit": "किलो", "amount": 240}]})
    client.post("/ingest/extracted", json={"image_hash": "sales-2", "shop_id": "shop-a", "kind": "sales", "page_date": "2026-11-19", "written_total": 999.0,
                                           "lines": [{"line_no": 1, "text": "चीनी 1 किलो 48", "item_name": "चीनी", "qty": 1, "unit": "किलो", "amount": 48}]})


def test_state_survives_restart(tmp_path):
    url = f"sqlite:///{tmp_path / 'gullak.db'}"
    first = create_app(raw_dir=tmp_path / "raw", db_url=url)
    run_day(TestClient(first))
    before = TestClient(first).get("/shops/shop-a/daily-summary", params={"target_date": "2026-11-19"}).json()
    sale_id = first.state.store.sales["shop-a"][0].sale_line_id

    second = create_app(raw_dir=tmp_path / "raw", db_url=url)
    c = TestClient(second)
    after = c.get("/shops/shop-a/daily-summary", params={"target_date": "2026-11-19"}).json()
    assert after == before
    assert after["profit"] == 40.0 and after["language"] == "hi"
    assert c.get(f"/shops/shop-a/lineage/{sale_id}").json()["lot_allocations"][0]["qty"] == 5
    assert second.state.store.stock_lots["shop-a"][0].qty_left == 15
    assert len(c.get("/shops/shop-a/review-queue").json()) == 1
    dup = c.post("/ingest/photo", data={"shop_id": "shop-a", "kind": "bill"}, files={"file": ("b.jpg", b"bill-bytes", "image/jpeg")}).json()
    assert dup["duplicate"] is True
    new = c.post("/ingest/extracted", json={"image_hash": "sales-3", "shop_id": "shop-a", "kind": "sales", "page_date": "2026-11-20", "written_total": 96.0,
                                            "lines": [{"line_no": 1, "text": "चीनी 2 किलो 96", "item_name": "चीनी", "qty": 2, "unit": "किलो", "amount": 96}]}).json()
    assert new["status"] == "processed"
    ids = [s.sale_line_id for s in second.state.store.sales["shop-a"]]
    assert len(ids) == len(set(ids)) == 2
    assert second.state.store.stock_lots["shop-a"][0].qty_left == 13


def test_no_database_means_memory_only(tmp_path, monkeypatch):
    monkeypatch.delenv("GULLAK_DATABASE_URL", raising=False)
    assert create_app(raw_dir=tmp_path / "raw").state.store.db is None
