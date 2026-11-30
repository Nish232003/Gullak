from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import JSON, Column, Date, DateTime, Float, Integer, MetaData, String, Table, create_engine, delete, insert, select
from sqlalchemy.pool import StaticPool

from gullak.pipeline.contracts import ItemPriceRecord, PhotoKind, RawImageRecord, SaleLotAllocation, StockLot
from gullak.pipeline.costing import CostedSaleLine
from gullak.pipeline.matching import CatalogItem, ItemMatcher

if TYPE_CHECKING:
    from gullak.pipeline.store import GullakStore

md = MetaData()
S = lambda: Column("shop_id", String(64), primary_key=True)

shops = Table("app_shops", md, S(), Column("user_id", String(64)), Column("name", String(200)),
              Column("shop_type", String(32)), Column("language", String(8)), Column("fuzzy_threshold", Float))
catalog_items = Table("app_catalog_items", md, S(), Column("item_id", String(64), primary_key=True), Column("name_en", String(200)),
                      Column("name_hi", String(200)), Column("base_unit", String(16)), Column("pack_qty", Float), Column("status", String(16)))
aliases = Table("app_aliases", md, S(), Column("alias_norm", String(200), primary_key=True), Column("item_id", String(64)))
raw_images = Table("app_raw_images", md, S(), Column("image_hash", String(64), primary_key=True), Column("kind", String(8)),
                   Column("uploaded_at", DateTime(timezone=True)), Column("status", String(16)), Column("file_path", String(500)))
stock_lots = Table("app_stock_lots", md, S(), Column("lot_id", String(32), primary_key=True), Column("item_id", String(64)),
                   Column("bill_id", String(32)), Column("received_on", Date), Column("qty_received", Float), Column("qty_left", Float),
                   Column("unit_cost", Float), Column("expiry_date", Date, nullable=True))
price_history = Table("app_price_history", md, S(), Column("seq", Integer, primary_key=True), Column("item_id", String(64)),
                      Column("selling_price", Float), Column("valid_from", Date), Column("valid_to", Date, nullable=True))
purchases = Table("app_purchases", md, S(), Column("seq", Integer, primary_key=True), Column("bill_id", String(32)), Column("item_id", String(64)),
                  Column("purchase_date", Date), Column("qty", Float), Column("unit_cost", Float), Column("total_cost", Float),
                  Column("source_image_hash", String(64)), Column("source_line_no", Integer))
sales = Table("app_sales", md, S(), Column("sale_line_id", String(32), primary_key=True), Column("item_id", String(64)), Column("sale_date", Date),
              Column("qty", Float), Column("amount", Float), Column("source_image_hash", String(64)), Column("source_line_no", Integer),
              Column("cogs", Float, nullable=True), Column("profit", Float, nullable=True), Column("cost_status", String(16)))
allocations = Table("app_sale_lot_allocations", md, S(), Column("sale_line_id", String(32), primary_key=True), Column("lot_id", String(32), primary_key=True),
                    Column("qty", Float), Column("unit_cost", Float))
reviews = Table("app_review_queue", md, S(), Column("review_id", String(32), primary_key=True), Column("image_hash", String(64)),
                Column("kind", String(8)), Column("page_date", Date, nullable=True), Column("issues", JSON), Column("lines", JSON), Column("status", String(16)))
bills = Table("app_pending_bills", md, S(), Column("bill_id", String(32), primary_key=True), Column("image_hash", String(64)),
              Column("bill_date", Date, nullable=True), Column("lines", JSON), Column("status", String(16)))
unmatched = Table("app_unmatched_counts", md, S(), Column("day", Date, primary_key=True), Column("n", Integer))
meta = Table("app_meta", md, Column("key", String(32), primary_key=True), Column("value", Integer))

SHOP_TABLES = (catalog_items, aliases, raw_images, stock_lots, price_history, purchases, allocations, sales, reviews, bills, unmatched, shops)


class Persistence:
    def __init__(self, url: str):
        if url.startswith(("postgresql://", "postgres://")):
            url = "postgresql+psycopg://" + url.split("://", 1)[1]
        kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
        if url in ("sqlite://", "sqlite:///:memory:"):
            kw["poolclass"] = StaticPool
        self.engine = create_engine(url, **kw)
        md.create_all(self.engine)

    def save_shop(self, store: GullakStore, shop_id: str) -> None:
        shop = store.shops[shop_id]
        matcher = store.matchers[shop_id]
        rows = {
            shops: [dict(shop_id=shop_id, user_id=shop.user_id, name=shop.name, shop_type=shop.shop_type,
                         language=shop.language, fuzzy_threshold=matcher.fuzzy_threshold)],
            catalog_items: [dict(shop_id=shop_id, item_id=i.item_id, name_en=i.name_en, name_hi=i.name_hi, base_unit=i.base_unit,
                                 pack_qty=i.pack_qty, status=i.status) for i in matcher.items.values()],
            aliases: [dict(shop_id=shop_id, alias_norm=a, item_id=i) for a, i in matcher.aliases.items()],
            raw_images: [dict(shop_id=shop_id, image_hash=r.image_hash, kind=r.kind.value, uploaded_at=r.uploaded_at, status=r.status,
                              file_path=r.file_path) for r in store.raw_images.values() if r.shop_id == shop_id],
            stock_lots: [l.model_dump(exclude={"shop_id"}) | {"shop_id": shop_id} for l in store.stock_lots.get(shop_id, [])],
            price_history: [p.model_dump(exclude={"shop_id"}) | {"shop_id": shop_id, "seq": n} for n, p in enumerate(store.price_history.get(shop_id, []))],
            purchases: [dict(shop_id=shop_id, seq=n, bill_id=p.bill_id, item_id=p.item_id, purchase_date=p.purchase_date, qty=p.qty,
                             unit_cost=p.unit_cost, total_cost=p.total_cost, source_image_hash=p.source_image_hash,
                             source_line_no=p.source_line_no) for n, p in enumerate(store.purchases.get(shop_id, []))],
            sales: [dict(shop_id=shop_id, sale_line_id=s.sale_line_id, item_id=s.item_id, sale_date=s.sale_date, qty=s.qty, amount=s.amount,
                         source_image_hash=s.source_image_hash, source_line_no=s.source_line_no, cogs=s.cogs, profit=s.profit,
                         cost_status=s.cost_status) for s in store.sales.get(shop_id, [])],
            allocations: [a.model_dump() | {"shop_id": shop_id} for s in store.sales.get(shop_id, []) for a in s.allocations],
            reviews: [dict(shop_id=shop_id, review_id=r.review_id, image_hash=r.image_hash, kind=r.kind.value, page_date=r.page_date,
                           issues=r.issues, lines=r.lines, status=r.status) for r in store.review_queue.values() if r.shop_id == shop_id],
            bills: [dict(shop_id=shop_id, bill_id=b["bill_id"], image_hash=b["image_hash"], bill_date=b["bill_date"], lines=b["lines"],
                         status=b["status"]) for b in store.pending_bills.values() if b["shop_id"] == shop_id],
            unmatched: [dict(shop_id=shop_id, day=d, n=n) for (s, d), n in store.unmatched_counts.items() if s == shop_id],
        }
        with self.engine.begin() as c:
            for t in SHOP_TABLES:
                c.execute(delete(t).where(t.c.shop_id == shop_id))
            for t in reversed(SHOP_TABLES):
                if rows[t]:
                    c.execute(insert(t), rows[t])
            c.execute(delete(meta).where(meta.c.key == "seq"))
            c.execute(insert(meta), [dict(key="seq", value=store._seq)])

    def load_into(self, store: GullakStore) -> None:
        from gullak.pipeline.store import PurchaseLineRecord, ReviewQueueEntry, ShopProfile
        with self.engine.connect() as c:
            q = lambda t, *order: c.execute(select(t).order_by(*order)).mappings().all()
            seq = c.execute(select(meta.c.value).where(meta.c.key == "seq")).scalar()
            store._seq = max(store._seq, seq or 0)
            items, alias_map = {}, {}
            for r in q(catalog_items, catalog_items.c.shop_id, catalog_items.c.item_id):
                items.setdefault(r["shop_id"], []).append(CatalogItem(r["item_id"], r["name_en"], r["name_hi"], r["base_unit"], r["pack_qty"], r["status"]))
            for r in q(aliases, aliases.c.shop_id):
                alias_map.setdefault(r["shop_id"], {})[r["alias_norm"]] = r["item_id"]
            for r in q(shops, shops.c.shop_id):
                sid = r["shop_id"]
                store.shops[sid] = ShopProfile(sid, r["user_id"], r["name"], r["shop_type"], r["language"])
                store.matchers[sid] = ItemMatcher(items.get(sid, []), alias_map.get(sid), fuzzy_threshold=r["fuzzy_threshold"])
                for k in (store.stock_lots, store.price_history, store.purchases, store.sales):
                    k.setdefault(sid, [])
            for r in q(raw_images, raw_images.c.uploaded_at):
                store.raw_images[f"{r['shop_id']}:{r['image_hash']}"] = RawImageRecord(
                    image_hash=r["image_hash"], shop_id=r["shop_id"], kind=PhotoKind(r["kind"]), uploaded_at=r["uploaded_at"],
                    status=r["status"], file_path=r["file_path"])
            for r in q(stock_lots, stock_lots.c.received_on, stock_lots.c.lot_id):
                store.stock_lots[r["shop_id"]].append(StockLot(**r))
            for r in q(price_history, price_history.c.shop_id, price_history.c.seq):
                store.price_history[r["shop_id"]].append(ItemPriceRecord(**{k: v for k, v in r.items() if k != "seq"}))
            for r in q(purchases, purchases.c.shop_id, purchases.c.seq):
                store.purchases[r["shop_id"]].append(PurchaseLineRecord(**{k: v for k, v in r.items() if k != "seq"}))
            allocs: dict[str, list[SaleLotAllocation]] = {}
            for r in q(allocations, allocations.c.sale_line_id):
                allocs.setdefault(r["sale_line_id"], []).append(SaleLotAllocation(**{k: v for k, v in r.items() if k != "shop_id"}))
            for r in q(sales, sales.c.shop_id, sales.c.sale_line_id):
                store.sales[r["shop_id"]].append(CostedSaleLine(**r, allocations=allocs.get(r["sale_line_id"], [])))
            for r in q(reviews, reviews.c.review_id):
                store.review_queue[r["review_id"]] = ReviewQueueEntry(r["review_id"], r["shop_id"], r["image_hash"], PhotoKind(r["kind"]),
                                                                      r["page_date"], r["issues"], r["lines"], r["status"])
            for r in q(bills, bills.c.bill_id):
                store.pending_bills[r["bill_id"]] = dict(r)
            for r in q(unmatched, unmatched.c.shop_id):
                store.unmatched_counts[(r["shop_id"], r["day"])] = r["n"]
