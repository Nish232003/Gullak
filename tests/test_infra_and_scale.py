from datetime import date

from gullak.benchmark.scale import run_scale_benchmark
from gullak.infra.db import PostgresRepository
from gullak.infra.storage import MinIORawStore, S3Config
from gullak.orchestration.flows import backfill_pipeline, nightly_shop_pipeline, run_backfill, run_nightly_shop
from gullak.pipeline.contracts import ExtractedLine, ExtractedPage, PhotoKind, StockLot
from gullak.pipeline.store import GullakStore


class _FakeS3Client:
    def __init__(self) -> None:
        self.buckets: set[str] = set()
        self.objects: dict[tuple[str, str], bytes] = {}

    def list_buckets(self):
        return {"Buckets": [{"Name": b} for b in self.buckets]}

    def create_bucket(self, Bucket: str):
        self.buckets.add(Bucket)

    def head_object(self, Bucket: str, Key: str):
        if (Bucket, Key) not in self.objects:
            raise KeyError(Key)
        return {"ContentLength": len(self.objects[(Bucket, Key)])}

    def put_object(self, Bucket: str, Key: str, Body: bytes, ContentType: str = "image/jpeg"):
        self.objects[(Bucket, Key)] = Body


class _FakeCursor:
    def __init__(self, executed: list) -> None:
        self.executed = executed

    def execute(self, sql: str, params=None):
        self.executed.append((sql.strip(), params))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeConn:
    def __init__(self) -> None:
        self.executed: list = []

    def cursor(self):
        return _FakeCursor(self.executed)


def test_minio_raw_store_deduplication():
    raw = MinIORawStore(config=S3Config(bucket="gullak-test"), client=_FakeS3Client())
    h1, uri1, dup1 = raw.put_photo("shop-1", b"photo-bytes", filename="reg.jpg")
    h2, uri2, dup2 = raw.put_photo("shop-1", b"photo-bytes", filename="reg.jpg")
    assert dup1 is False
    assert dup2 is True
    assert h1 == h2
    assert uri1 == uri2
    assert uri1.startswith("s3://gullak-test/shop-1/")


def test_postgres_repository_upserts():
    conn = _FakeConn()
    repo = PostgresRepository(conn=conn)
    repo.init_schema()
    repo.upsert_shop("s1", "u1", "Sharma Store", shop_type="retail", language="hi")
    repo.upsert_daily_mart("s1", date(2026, 11, 25), 1000.0, 800.0, 200.0, 12)
    assert len(conn.executed) == 4
    assert "ON CONFLICT (shop_id, date) DO UPDATE" in conn.executed[-1][0]


def test_prefect_flows_idempotent_rerun():
    assert hasattr(nightly_shop_pipeline, "fn")
    assert hasattr(backfill_pipeline, "fn")

    store = GullakStore(seed_reference=True)
    store.create_shop("s1", "u1", "Test Shop", language="en")
    store.stock_lots["s1"].append(
        StockLot(
            lot_id="L1", shop_id="s1", item_id="sugar", bill_id="B1",
            received_on=date(2026, 11, 24), qty_received=50, qty_left=50, unit_cost=40.0,
        )
    )
    page = ExtractedPage(
        image_hash="day1-hash",
        shop_id="s1",
        kind=PhotoKind.SALES,
        page_date=date(2026, 11, 25),
        written_total=96.0,
        lines=[ExtractedLine(line_no=1, text="चीनी 2 किलो 96", item_name="चीनी", qty=2, unit="किलो", amount=96)],
    )

    first = run_nightly_shop(store=store, shop_id="s1", target_date=date(2026, 11, 25), pages=[page])
    second = run_nightly_shop(store=store, shop_id="s1", target_date=date(2026, 11, 25), pages=[page])

    assert first["summary"]["sales"] == 96.0
    assert second["summary"]["sales"] == 96.0
    assert second["summary"]["profit"] == 16.0
    assert second["processed"][0]["status"] == "already_processed"

    bf = run_backfill(
        store=store,
        shop_id="s1",
        start_date=date(2026, 11, 25),
        end_date=date(2026, 11, 26),
        pages_by_date={date(2026, 11, 25): [page]},
    )
    assert len(bf) == 2


def test_scale_benchmark_pandas_vs_duckdb_parity():
    out = run_scale_benchmark(n_shops=20, days=5, lines_per_shop_day=10, seed=1)
    p_res, d_res = out["results"]
    assert p_res["daily_rows"] == d_res["daily_rows"] == 100
    assert p_res["top_item_rows"] == d_res["top_item_rows"]
    assert p_res["restock_alerts"] == d_res["restock_alerts"]
    assert abs(p_res["total_sales"] - d_res["total_sales"]) < 1e-2
    assert abs(p_res["total_profit"] - d_res["total_profit"]) < 1e-2
