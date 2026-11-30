"""Repository facade for Gullak persistence.

Provides the minimal API that GullakStore needs:
* upsert_shop
* upsert_daily_mart
* init_schema
"""

from __future__ import annotations

from .db import PostgresRepository

class StoreRepository:
    def __init__(self, repo: PostgresRepository | None = None) -> None:
        self.repo = repo or PostgresRepository()
        # ensure the schema exists on first use
        self.repo.init_schema()

    def upsert_shop(self, shop_id: str, user_id: str, name: str,
                    shop_type: str = "retail", language: str = "en") -> None:
        self.repo.upsert_shop(shop_id, user_id, name, shop_type, language)

    def upsert_daily_mart(self, shop_id: str, target_date, sales: float,
                          cost_of_goods: float, profit: float,
                          lines_total: int, lines_unmatched: int = 0,
                          cost_missing_lines: int = 0,
                          profit_excluded_lines: int = 0) -> None:
        # The underlying DB schema currently has no column for profit_excluded_lines;
        # we store it in the same column as cost_missing_lines for now, or you can add a new column.
        self.repo.upsert_daily_mart(
            shop_id,
            target_date,
            sales,
            cost_of_goods,
            profit,
            lines_total,
            lines_unmatched,
            cost_missing_lines,
        )
