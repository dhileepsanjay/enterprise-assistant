import pytest

from app.sql_guard import SqlRejected, validate

ALLOWED = [
    "SELECT COUNT(*) FROM orders",
    "select count(*) from orders o join customers c on c.id = o.customer_id where c.full_name = 'Rahul Sharma';",
    "SELECT SUM(oi.quantity * oi.unit_price_inr) AS revenue FROM order_items oi JOIN orders o ON o.id = oi.order_id "
    "JOIN customers c ON c.id = o.customer_id WHERE c.city = 'Hyderabad' AND o.status <> 'cancelled'",
    "WITH p AS (SELECT id FROM products WHERE warranty_tier = 'premium') SELECT COUNT(*) FROM order_items WHERE product_id IN (SELECT id FROM p)",
    "SELECT city FROM customers UNION SELECT name FROM products",
    "SELECT COUNT(DISTINCT customer_id) FROM public.orders WHERE status = 'pending'",
    "SELECT date_trunc('month', ordered_at) m, count(*) FROM orders GROUP BY 1 ORDER BY 1",
]

REJECTED = [
    ("DELETE FROM orders", "only SELECT"),
    ("UPDATE orders SET status = 'cancelled'", "only SELECT"),
    ("INSERT INTO orders VALUES (1, 1, 'pending', now())", "only SELECT"),
    ("DROP TABLE orders", "only SELECT"),
    ("SELECT 1; DELETE FROM orders", "one statement"),
    ("SELECT 1; SELECT 2", "one statement"),
    ("SELECT 1 -- ; DELETE FROM orders", "comments"),
    ("SELECT 1 /* hidden */ FROM orders", "comments"),
    ("SELECT * FROM users", "not allowed"),
    ("SELECT * FROM documents", "not allowed"),
    ("SELECT * FROM chunks", "not allowed"),
    ("SELECT * FROM pg_catalog.pg_user", "not allowed"),
    ("SELECT * FROM information_schema.tables", "not allowed"),
    ("SELECT pg_sleep(10)", "not allowed"),
    ("SELECT set_config('statement_timeout', '0', false)", "not allowed"),
    ("SELECT query_to_xml('select * from users', true, true, '')", "not allowed"),
    ("SELECT * INTO new_table FROM customers", "not allowed"),
    ("SELECT * FROM orders FOR UPDATE", "not allowed"),
    ("SELECT $$x$$", "dollar"),
    ("SELECT * FROM generate_series(1, 1000000000)", "not allowed"),
    ("WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d", "not allowed"),
    ("", "empty"),
    ("COPY orders TO '/tmp/x'", ""),
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_allowed(sql):
    assert validate(sql)


@pytest.mark.parametrize("sql,reason", REJECTED)
def test_rejected(sql, reason):
    with pytest.raises(SqlRejected) as e:
        validate(sql)
    assert reason in str(e.value)
