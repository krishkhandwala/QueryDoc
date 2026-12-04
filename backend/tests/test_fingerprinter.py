from app.services.fingerprinter import QueryFingerprinter


def test_equivalent_parameterized_queries_share_fingerprint():
    fp = QueryFingerprinter()
    r1 = fp.fingerprint("SELECT id, total_cents FROM orders WHERE customer_id = 42 AND status = 'paid'")
    r2 = fp.fingerprint("SELECT id, total_cents FROM orders WHERE customer_id = 999 AND status = 'pending'")
    r3 = fp.fingerprint("SELECT id, total_cents FROM orders WHERE customer_id = $1 AND status = $2")

    assert r1.parse_succeeded is True
    assert r1.fingerprint_hash == r2.fingerprint_hash == r3.fingerprint_hash
    assert r1.query_type == "SELECT"
    assert "orders" in r1.tables_referenced
    assert "customer_id" in r1.where_columns
    assert "status" in r1.where_columns


def test_in_list_collapsing():
    fp = QueryFingerprinter()
    r1 = fp.fingerprint("SELECT * FROM products WHERE id IN (1, 2, 3)")
    r2 = fp.fingerprint("SELECT * FROM products WHERE id IN (10, 20, 30, 40, 50)")
    assert r1.fingerprint_hash == r2.fingerprint_hash
    assert r1.has_select_star is True


def test_semantically_different_queries_do_not_collide():
    fp = QueryFingerprinter()
    q_orders = fp.fingerprint("SELECT id FROM orders WHERE customer_id = 1")
    q_customers = fp.fingerprint("SELECT id FROM customers WHERE customer_id = 1")
    q_sorted = fp.fingerprint("SELECT id FROM orders WHERE customer_id = 1 ORDER BY created_at DESC")
    q_is_null = fp.fingerprint("SELECT id FROM orders WHERE customer_id IS NULL")

    hashes = {q_orders.fingerprint_hash, q_customers.fingerprint_hash, q_sorted.fingerprint_hash, q_is_null.fingerprint_hash}
    assert len(hashes) == 4


def test_leading_wildcard_and_offset_detection():
    fp = QueryFingerprinter()
    r = fp.fingerprint("SELECT id, name FROM products WHERE name ILIKE '%pro%' ORDER BY price_cents DESC LIMIT 20 OFFSET 100")
    assert r.has_leading_wildcard_like is True
    assert r.has_offset is True
    assert "price_cents" in r.order_by_columns
