from datetime import date

from gullak.pipeline.costing import CostedSaleLine, compute_daily_mart

D = date(2026, 11, 30)


def line(sid, item, amount, cogs):
    status = "ok" if cogs is not None else "cost_missing"
    profit = round(amount - cogs, 2) if cogs is not None else None
    return CostedSaleLine(sid, "shop", item, D, 1, amount, "h", 1, cogs, profit, status)


def test_cost_missing_sales_are_not_counted_as_profit():
    m = compute_daily_mart("shop", D, [line("s1", "atta", 180, 160), line("s2", "ghee", 330, None)])
    assert m.sales == 510
    assert m.cost_of_goods == 160
    assert m.profit == 20
    assert m.cost_missing_lines == 1
    assert m.sales_cost_missing == 330


def test_profit_equals_costed_sales_minus_cogs():
    m = compute_daily_mart("shop", D, [line("s1", "atta", 180, 160), line("s2", "rice", 92, 80)])
    assert m.profit == m.sales - m.cost_of_goods == 32
    assert m.sales_cost_missing == 0


def test_digits_from_all_supported_scripts():
    from gullak.pipeline.validate import normalize_digits
    assert normalize_digits("१२३ ૪૫૬ ௭௮௯ ౧౦") == "123 456 789 10"
    assert normalize_digits("৫ ੬ ୭ ೮ ൯") == "5 6 7 8 9"
