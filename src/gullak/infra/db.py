from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Any

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "sql" / "schema.sql"


def default_dsn() -> str:
    return os.getenv(
        "GULLAK_DATABASE_URL",
        "postgresql://kirana:kirana@localhost:5432/kirana",
    )


class PostgresRepository:
    """Postgres persistence layer for Gullak's multi-tenant star schema."""

    def __init__(self, dsn: str | None = None, conn: Any | None = None) -> None:
        self.dsn = dsn or default_dsn()
        self._conn = conn

    def connect(self) -> Any:
        if self._conn is not None:
            return self._conn
        import psycopg

        self._conn = psycopg.connect(self.dsn, autocommit=True)
        return self._conn

    def init_schema(self, schema_path: Path = SCHEMA_PATH) -> None:
        conn = self.connect()
        sql_text = schema_path.read_text(encoding="utf-8")
        with conn.cursor() as cur:
            cur.execute(sql_text)

    def upsert_shop(
        self,
        shop_id: str,
        user_id: str,
        name: str,
        shop_type: str = "retail",
        language: str = "en",
    ) -> None:
        conn = self.connect()
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users (user_id) VALUES (%s) ON CONFLICT (user_id) DO NOTHING",
                (user_id,),
            )
            cur.execute(
                """
                INSERT INTO shops (shop_id, user_id, name, shop_type, language)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (shop_id) DO UPDATE
                SET name = EXCLUDED.name, shop_type = EXCLUDED.shop_type, language = EXCLUDED.language
                """,
                (shop_id, user_id, name, shop_type, language),
            )

    def upsert_daily_mart(
        self,
        shop_id: str,
        target_date: date,
        sales: float,
        cost_of_goods: float,
        profit: float,
        lines_total: int,
        lines_unmatched: int = 0,
        cost_missing_lines: int = 0,
    ) -> None:
        """Idempotent upsert for daily profit mart (safe reruns never double-count)."""
        conn = self.connect()
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO mart_daily_profit
                    (shop_id, date, sales, cost_of_goods, profit, lines_total, lines_unmatched, cost_missing_lines)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (shop_id, date) DO UPDATE SET
                    sales = EXCLUDED.sales,
                    cost_of_goods = EXCLUDED.cost_of_goods,
                    profit = EXCLUDED.profit,
                    lines_total = EXCLUDED.lines_total,
                    lines_unmatched = EXCLUDED.lines_unmatched,
                    cost_missing_lines = EXCLUDED.cost_missing_lines
                """,
                (shop_id, target_date, sales, cost_of_goods, profit, lines_total, lines_unmatched, cost_missing_lines),
            )
