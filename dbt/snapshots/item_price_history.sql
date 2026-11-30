{% snapshot item_price_snapshot %}

{{
    config(
      target_schema='snapshots',
      unique_key="shop_id || '-' || item_id",
      strategy='check',
      check_cols=['selling_price']
    )
}}

select
    shop_id,
    item_id,
    selling_price,
    valid_from
from {{ source('gullak_raw', 'item_price_history') }}
where valid_to is null

{% endsnapshot %}
