UPDATE orders SET status = lower(status) WHERE status <> lower(status);
ALTER TABLE products    DROP CONSTRAINT IF EXISTS chk_products_price;
ALTER TABLE products    ADD  CONSTRAINT chk_products_price  CHECK (price > 0);
ALTER TABLE products    DROP CONSTRAINT IF EXISTS chk_products_stock;
ALTER TABLE products    ADD  CONSTRAINT chk_products_stock  CHECK (stock_qty >= 0);
ALTER TABLE reviews     DROP CONSTRAINT IF EXISTS chk_reviews_rating;
ALTER TABLE reviews     ADD  CONSTRAINT chk_reviews_rating  CHECK (rating BETWEEN 1 AND 5);
ALTER TABLE order_items DROP CONSTRAINT IF EXISTS chk_order_items_qty;
ALTER TABLE order_items ADD  CONSTRAINT chk_order_items_qty CHECK (quantity > 0 AND unit_price >= 0);
ALTER TABLE orders      DROP CONSTRAINT IF EXISTS chk_orders_status;
ALTER TABLE orders      ADD  CONSTRAINT chk_orders_status
    CHECK (status IN ('new', 'processing', 'shipped', 'delivered', 'cancelled'));
ALTER TABLE payments    DROP CONSTRAINT IF EXISTS chk_payments_amount;
ALTER TABLE payments    ADD  CONSTRAINT chk_payments_amount CHECK (amount >= 0);


CREATE INDEX IF NOT EXISTS idx_orders_user         ON orders(user_id);
CREATE INDEX IF NOT EXISTS idx_order_items_order   ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_order_items_product ON order_items(product_id);
CREATE INDEX IF NOT EXISTS idx_reviews_product     ON reviews(product_id);


CREATE OR REPLACE VIEW v_order_summary AS
SELECT o.order_id,
       o.order_date,
       o.status,
       u.user_id,
       u.full_name                              AS customer,
       COUNT(oi.order_item_id)                  AS lines,
       COALESCE(SUM(oi.quantity), 0)            AS units,
       COALESCE(SUM(oi.quantity * oi.unit_price), 0) AS total_amount
FROM orders o
JOIN users u            ON u.user_id = o.user_id
LEFT JOIN order_items oi ON oi.order_id = o.order_id
GROUP BY o.order_id, u.user_id;


CREATE OR REPLACE VIEW v_product_stats AS
SELECT p.product_id,
       p.title,
       c.name          AS category,
       s.company_name  AS seller,
       p.price,
       p.stock_qty,
       COALESCE(r.avg_rating, 0) AS avg_rating,
       COALESCE(r.reviews, 0)    AS reviews,
       COALESCE(x.sold, 0)       AS units_sold
FROM products p
JOIN categories c ON c.category_id = p.category_id
JOIN sellers s    ON s.seller_id   = p.seller_id
LEFT JOIN (SELECT product_id, ROUND(AVG(rating), 2) AS avg_rating, COUNT(*) AS reviews
           FROM reviews GROUP BY product_id) r ON r.product_id = p.product_id
LEFT JOIN (SELECT oi.product_id, SUM(oi.quantity) AS sold
           FROM order_items oi JOIN orders o ON o.order_id = oi.order_id
           WHERE o.status <> 'cancelled'
           GROUP BY oi.product_id) x ON x.product_id = p.product_id
WHERE p.is_active;

`
CREATE OR REPLACE FUNCTION fn_seller_revenue(p_seller_id INT,
                                             p_from DATE DEFAULT '2000-01-01',
                                             p_to   DATE DEFAULT CURRENT_DATE)
RETURNS NUMERIC(14,2)
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_total NUMERIC(14,2);
BEGIN
    IF NOT EXISTS (SELECT 1 FROM sellers WHERE seller_id = p_seller_id) THEN
        RAISE EXCEPTION 'Seller % does not exist', p_seller_id;
    END IF;

    SELECT COALESCE(SUM(oi.quantity * oi.unit_price), 0)
      INTO v_total
      FROM order_items oi
      JOIN orders   o ON o.order_id   = oi.order_id
      JOIN products p ON p.product_id = oi.product_id
     WHERE p.seller_id = p_seller_id
       AND o.status   <> 'cancelled'
       AND o.order_date BETWEEN p_from AND p_to;

    RETURN v_total;
END;
$$;


CREATE OR REPLACE PROCEDURE sp_cancel_order(p_order_id INT)
LANGUAGE plpgsql AS $$
DECLARE
    v_status VARCHAR(50);
BEGIN
    SELECT status INTO v_status FROM orders WHERE order_id = p_order_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Order % not found', p_order_id;
    END IF;
    IF v_status IN ('shipped', 'delivered', 'cancelled') THEN
        RAISE EXCEPTION 'Order % has status "%" and cannot be cancelled', p_order_id, v_status;
    END IF;

    UPDATE orders SET status = 'cancelled' WHERE order_id = p_order_id;

    UPDATE products p
       SET stock_qty = p.stock_qty + oi.quantity
      FROM order_items oi
     WHERE oi.order_id = p_order_id AND oi.product_id = p.product_id;

    UPDATE payments SET status = 'refunded'
     WHERE order_id = p_order_id AND status = 'paid';
END;
$$;

CREATE TABLE IF NOT EXISTS order_status_history (
    history_id  SERIAL PRIMARY KEY,
    order_id    INT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    old_status  VARCHAR(50),
    new_status  VARCHAR(50) NOT NULL,
    changed_at  TIMESTAMP NOT NULL DEFAULT now(),
    changed_by  TEXT NOT NULL DEFAULT current_user
);

CREATE OR REPLACE FUNCTION trg_order_status_guard()
RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status IS NOT DISTINCT FROM OLD.status THEN
        RETURN NEW;
    END IF;


    IF OLD.status = 'cancelled' THEN
        RAISE EXCEPTION 'Order %: a cancelled order cannot be reopened (attempted "%")',
              OLD.order_id, NEW.status;
    END IF;

   
    IF OLD.status = 'delivered' AND NEW.status IN ('new', 'processing', 'shipped') THEN
        RAISE EXCEPTION 'Order %: delivered order cannot return to "%"', OLD.order_id, NEW.status;
    END IF;

 
    INSERT INTO order_status_history(order_id, old_status, new_status)
    VALUES (OLD.order_id, OLD.status, NEW.status);

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS order_status_guard ON orders;
CREATE TRIGGER order_status_guard
    BEFORE UPDATE OF status ON orders
    FOR EACH ROW
    EXECUTE FUNCTION trg_order_status_guard();


