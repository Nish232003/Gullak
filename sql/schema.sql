-- Gullak Postgres Schema (Multi-tenant Star Schema + Lineage + Review Queue)

CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    phone TEXT
);

CREATE TABLE IF NOT EXISTS shops (
    shop_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(user_id),
    name TEXT NOT NULL,
    shop_type TEXT NOT NULL DEFAULT 'retail',
    language TEXT NOT NULL DEFAULT 'en',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS raw_images (
    image_hash TEXT NOT NULL,
    shop_id TEXT NOT NULL REFERENCES shops(shop_id),
    kind TEXT NOT NULL CHECK (kind IN ('sales', 'bill')),
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    status TEXT NOT NULL DEFAULT 'queued',
    object_uri TEXT NOT NULL,
    PRIMARY KEY (shop_id, image_hash)
);

CREATE TABLE IF NOT EXISTS extracted_lines (
    shop_id TEXT NOT NULL,
    image_hash TEXT NOT NULL,
    line_no INT NOT NULL,
    raw_text TEXT NOT NULL,
    item_name TEXT,
    qty NUMERIC(12, 4),
    unit TEXT,
    amount NUMERIC(12, 2),
    confidence NUMERIC(4, 3),
    PRIMARY KEY (shop_id, image_hash, line_no),
    FOREIGN KEY (shop_id, image_hash) REFERENCES raw_images(shop_id, image_hash)
);

CREATE TABLE IF NOT EXISTS items (
    shop_id TEXT NOT NULL REFERENCES shops(shop_id),
    item_id TEXT NOT NULL,
    name_en TEXT NOT NULL,
    name_local TEXT NOT NULL,
    base_unit TEXT NOT NULL,
    pack_qty NUMERIC(12, 4) NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'approved' CHECK (status IN ('draft', 'approved')),
    PRIMARY KEY (shop_id, item_id)
);

CREATE TABLE IF NOT EXISTS item_aliases (
    shop_id TEXT NOT NULL,
    alias_text TEXT NOT NULL,
    item_id TEXT NOT NULL,
    PRIMARY KEY (shop_id, alias_text),
    FOREIGN KEY (shop_id, item_id) REFERENCES items(shop_id, item_id)
);

CREATE TABLE IF NOT EXISTS stock_lots (
    lot_id TEXT PRIMARY KEY,
    shop_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    bill_id TEXT NOT NULL,
    received_on DATE NOT NULL,
    qty_received NUMERIC(12, 4) NOT NULL,
    qty_left NUMERIC(12, 4) NOT NULL,
    unit_cost NUMERIC(12, 4) NOT NULL,
    expiry_date DATE,
    FOREIGN KEY (shop_id, item_id) REFERENCES items(shop_id, item_id)
);

CREATE TABLE IF NOT EXISTS fct_purchases (
    purchase_line_id TEXT PRIMARY KEY,
    bill_id TEXT NOT NULL,
    shop_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    purchase_date DATE NOT NULL,
    qty NUMERIC(12, 4) NOT NULL,
    unit_cost NUMERIC(12, 4) NOT NULL,
    total_cost NUMERIC(12, 2) NOT NULL,
    source_image_hash TEXT NOT NULL,
    source_line_no INT NOT NULL
);

CREATE TABLE IF NOT EXISTS fct_sales (
    sale_line_id TEXT PRIMARY KEY,
    shop_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    sale_date DATE NOT NULL,
    qty NUMERIC(12, 4) NOT NULL,
    amount NUMERIC(12, 2) NOT NULL,
    cogs NUMERIC(12, 2),
    profit NUMERIC(12, 2),
    cost_status TEXT NOT NULL CHECK (cost_status IN ('ok', 'cost_missing')),
    source_image_hash TEXT NOT NULL,
    source_line_no INT NOT NULL
);

CREATE TABLE IF NOT EXISTS sale_lot_allocations (
    sale_line_id TEXT NOT NULL REFERENCES fct_sales(sale_line_id) ON DELETE CASCADE,
    lot_id TEXT NOT NULL REFERENCES stock_lots(lot_id),
    qty NUMERIC(12, 4) NOT NULL,
    unit_cost NUMERIC(12, 4) NOT NULL,
    PRIMARY KEY (sale_line_id, lot_id)
);

CREATE TABLE IF NOT EXISTS item_price_history (
    shop_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    selling_price NUMERIC(12, 2) NOT NULL,
    valid_from DATE NOT NULL,
    valid_to DATE,
    PRIMARY KEY (shop_id, item_id, valid_from)
);

CREATE TABLE IF NOT EXISTS mart_daily_profit (
    shop_id TEXT NOT NULL REFERENCES shops(shop_id),
    date DATE NOT NULL,
    sales NUMERIC(14, 2) NOT NULL,
    cost_of_goods NUMERIC(14, 2) NOT NULL,
    profit NUMERIC(14, 2) NOT NULL,
    lines_total INT NOT NULL,
    lines_unmatched INT NOT NULL DEFAULT 0,
    cost_missing_lines INT NOT NULL DEFAULT 0,
    PRIMARY KEY (shop_id, date)
);
