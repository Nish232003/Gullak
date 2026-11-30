{{ config(
    materialized='incremental',
    unique_key=['shop_id', 'sale_date']
) }}

with sales_with_cost as (
    select
        s.shop_id,
        s.sale_date,
        s.sale_line_id,
        s.amount,
        s.cost_status,
        coalesce(sum(a.qty * a.unit_cost), 0) as lot_cogs
    from {{ source('gullak_raw', 'fct_sales') }} s
    left join {{ source('gullak_raw', 'sale_lot_allocations') }} a
        on s.sale_line_id = a.sale_line_id
    {% if is_incremental() %}
    where s.sale_date >= (select coalesce(max(sale_date), date '1900-01-01') from {{ this }})
    {% endif %}
    group by 1, 2, 3, 4, 5
)

select
    shop_id,
    sale_date,
    round(sum(amount), 2) as sales,
    round(sum(case when cost_status = 'ok' then lot_cogs else 0 end), 2) as cost_of_goods,
    round(sum(amount) - sum(case when cost_status = 'ok' then lot_cogs else 0 end), 2) as profit,
    count(*) as lines_total,
    sum(case when cost_status = 'cost_missing' then 1 else 0 end) as cost_missing_lines
from sales_with_cost
group by 1, 2
