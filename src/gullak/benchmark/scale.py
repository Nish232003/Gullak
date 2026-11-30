from __future__ import annotations

import argparse
import json
import time
import tracemalloc
from datetime import date, timedelta
from typing import Any

import duckdb
import numpy as np
import pandas as pd


def generate_multi_shop_dataset(
    n_shops: int = 1000,
    days: int = 30,
    lines_per_shop_day: int = 35,
    seed: int = 42,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Generate a vectorized synthetic dataset of N shops over D days for benchmarking."""
    rng = np.random.default_rng(seed)
    n_rows = n_shops * days * lines_per_shop_day

    shop_ids = np.repeat(np.arange(1, n_shops + 1), days * lines_per_shop_day)
    day_offsets = np.tile(np.repeat(np.arange(days), lines_per_shop_day), n_shops)
    start_ord = date(2026, 10, 1).toordinal()
    dates = pd.to_datetime([date.fromordinal(start_ord + int(d)) for d in range(days)])
    sale_dates = dates.values[day_offsets]

    item_ids = rng.integers(1, 61, size=n_rows)
    qtys = rng.integers(1, 5, size=n_rows).astype(np.float64)
    unit_costs = rng.uniform(20.0, 150.0, size=n_rows).round(2)
    margins = rng.uniform(1.05, 1.25, size=n_rows)
    amounts = (qtys * unit_costs * margins).round(2)
    cogs = (qtys * unit_costs).round(2)

    sales_df = pd.DataFrame(
        {
            "shop_id": shop_ids,
            "sale_date": sale_dates,
            "item_id": item_ids,
            "qty": qtys,
            "amount": amounts,
            "cogs": cogs,
        }
    )

    # Current stock snapshot per (shop_id, item_id)
    inv_shops = np.repeat(np.arange(1, n_shops + 1), 60)
    inv_items = np.tile(np.arange(1, 61), n_shops)
    inv_stock = rng.uniform(0.0, 120.0, size=n_shops * 60).round(2)
    inventory_df = pd.DataFrame(
        {
            "shop_id": inv_shops,
            "item_id": inv_items,
            "stock": inv_stock,
        }
    )
    return sales_df, inventory_df


def run_pandas_workload(
    sales_df: pd.DataFrame,
    inventory_df: pd.DataFrame,
    days: int,
) -> dict[str, Any]:
    tracemalloc.start()
    t0 = time.perf_counter()

    daily = (
        sales_df.groupby(["shop_id", "sale_date"], as_index=False)
        .agg(
            sales=("amount", "sum"),
            cogs=("cogs", "sum"),
            lines=("amount", "size"),
        )
    )
    daily["profit"] = daily["sales"] - daily["cogs"]

    top_items = (
        sales_df.groupby(["shop_id", "item_id"], as_index=False)
        .agg(revenue=("amount", "sum"), total_qty=("qty", "sum"))
        .sort_values(["shop_id", "revenue"], ascending=[True, False])
        .groupby("shop_id")
        .head(5)
    )

    avg_daily = (
        sales_df.groupby(["shop_id", "item_id"], as_index=False)["qty"]
        .sum()
        .assign(daily_demand=lambda d: d["qty"] / float(days))
    )
    merged = inventory_df.merge(avg_daily, on=["shop_id", "item_id"], how="inner")
    restock = merged[merged["stock"] < merged["daily_demand"] * 3.0]

    elapsed = time.perf_counter() - t0
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    return {
        "engine": "pandas",
        "seconds": round(elapsed, 4),
        "peak_memory_mb": round(peak_bytes / (1024 * 1024), 2),
        "daily_rows": int(len(daily)),
        "top_item_rows": int(len(top_items)),
        "restock_alerts": int(len(restock)),
        "total_sales": round(float(daily["sales"].sum()), 2),
        "total_profit": round(float(daily["profit"].sum()), 2),
    }


def run_duckdb_workload(
    sales_df: pd.DataFrame,
    inventory_df: pd.DataFrame,
    days: int,
) -> dict[str, Any]:
    tracemalloc.start()
    t0 = time.perf_counter()

    con = duckdb.connect(database=":memory:")
    con.register("sales_tbl", sales_df)
    con.register("inventory_tbl", inventory_df)

    daily = con.execute(
        """
        SELECT
            shop_id,
            sale_date,
            SUM(amount) AS sales,
            SUM(cogs) AS cogs,
            SUM(amount) - SUM(cogs) AS profit,
            COUNT(*) AS lines
        FROM sales_tbl
        GROUP BY 1, 2
        """
    ).fetchdf()

    top_items = con.execute(
        """
        WITH agg AS (
            SELECT shop_id, item_id, SUM(amount) AS revenue, SUM(qty) AS total_qty
            FROM sales_tbl
            GROUP BY 1, 2
        ),
        ranked AS (
            SELECT *, ROW_NUMBER() OVER (PARTITION BY shop_id ORDER BY revenue DESC) AS rn
            FROM agg
        )
        SELECT shop_id, item_id, revenue, total_qty
        FROM ranked
        WHERE rn <= 5
        """
    ).fetchdf()

    restock = con.execute(
        f"""
        WITH demand AS (
            SELECT shop_id, item_id, SUM(qty) / {float(days)} AS daily_demand
            FROM sales_tbl
            GROUP BY 1, 2
        )
        SELECT i.shop_id, i.item_id, i.stock, d.daily_demand
        FROM inventory_tbl i
        JOIN demand d USING (shop_id, item_id)
        WHERE i.stock < d.daily_demand * 3.0
        """
    ).fetchdf()

    con.close()
    elapsed = time.perf_counter() - t0
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    return {
        "engine": "duckdb",
        "seconds": round(elapsed, 4),
        "peak_memory_mb": round(peak_bytes / (1024 * 1024), 2),
        "daily_rows": int(len(daily)),
        "top_item_rows": int(len(top_items)),
        "restock_alerts": int(len(restock)),
        "total_sales": round(float(daily["sales"].sum()), 2),
        "total_profit": round(float(daily["profit"].sum()), 2),
    }


def run_scale_benchmark(
    n_shops: int = 1000,
    days: int = 30,
    lines_per_shop_day: int = 35,
    seed: int = 42,
) -> dict[str, Any]:
    t_gen = time.perf_counter()
    sales_df, inventory_df = generate_multi_shop_dataset(
        n_shops=n_shops,
        days=days,
        lines_per_shop_day=lines_per_shop_day,
        seed=seed,
    )
    gen_seconds = round(time.perf_counter() - t_gen, 4)

    pandas_res = run_pandas_workload(sales_df, inventory_df, days=days)
    duckdb_res = run_duckdb_workload(sales_df, inventory_df, days=days)

    speedup = round(pandas_res["seconds"] / max(1e-6, duckdb_res["seconds"]), 2)
    winner = "duckdb" if duckdb_res["seconds"] < pandas_res["seconds"] else "pandas"

    return {
        "config": {
            "shops": n_shops,
            "days": days,
            "lines_per_shop_day": lines_per_shop_day,
            "total_sales_rows": len(sales_df),
            "generation_seconds": gen_seconds,
        },
        "results": [pandas_res, duckdb_res],
        "winner": winner,
        "duckdb_speedup_vs_pandas": speedup,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Gullak analytics at 1,000-shop scale")
    parser.add_argument("--shops", type=int, default=1000)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--lines-per-day", type=int, default=35)
    args = parser.parse_args()

    out = run_scale_benchmark(
        n_shops=args.shops,
        days=args.days,
        lines_per_shop_day=args.lines_per_day,
    )
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
