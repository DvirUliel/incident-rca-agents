CREATE TABLE orders (
    id          BIGSERIAL PRIMARY KEY,
    customer_id TEXT           NOT NULL,
    amount      NUMERIC(10, 2) NOT NULL CHECK (amount > 0),
    currency    CHAR(3),
    status      TEXT           NOT NULL CHECK (status IN ('pending', 'paid', 'payment_failed')),
    charge_id   TEXT,
    created_at  TIMESTAMPTZ    NOT NULL DEFAULT now()
);

-- Serves the per-customer history lookup done on every new order.
CREATE INDEX orders_customer_created_idx ON orders (customer_id, created_at);
