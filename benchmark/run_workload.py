"""
Executes deliberately inefficient SQL workloads against the benchmark PostgreSQL instance
so QueryDoctor can collect pg_stat_statements metrics and verify diagnostic rules.
"""
import argparse
import os
import random
import psycopg2

WORKLOAD_QUERIES = [
    # 1. Unindexed filter + ORDER BY sort on orders
    (
        "unindexed_orders_status_sort",
        "SELECT id, customer_id, total_cents, created_at FROM orders WHERE status = %s ORDER BY created_at DESC LIMIT 50 OFFSET 200",
        lambda rng: (rng.choice(["pending", "paid", "shipped", "delivered"]),),
    ),
    # 2. Leading wildcard ILIKE preventing B-tree usage
    (
        "leading_wildcard_product_search",
        "SELECT id, sku, name, price_cents FROM products WHERE name ILIKE %s ORDER BY price_cents DESC LIMIT 25",
        lambda rng: (f"%{rng.choice(['Pro', 'Lite', 'Max', 'Classic'])}%",),
    ),
    # 3. Multi-table join on unindexed foreign keys
    (
        "unindexed_multi_join",
        """
        SELECT o.id, c.full_name, p.name, oi.quantity, pay.status
        FROM orders o
        JOIN customers c ON c.id = o.customer_id
        JOIN order_items oi ON oi.order_id = o.id
        JOIN products p ON p.id = oi.product_id
        JOIN payments pay ON pay.order_id = o.id
        WHERE o.shipping_city = %s AND pay.status = %s
        ORDER BY o.total_cents DESC
        LIMIT 100
        """,
        lambda rng: (rng.choice(["Mumbai", "Bengaluru", "Delhi"]), rng.choice(["captured", "failed"])),
    ),
    # 4. High-frequency N+1 style lookup on unindexed transactions.customer_id
    (
        "high_freq_customer_transactions",
        "SELECT id, tx_type, amount_cents, created_at FROM transactions WHERE customer_id = %s ORDER BY created_at DESC",
        lambda rng: (rng.randint(1, 2000),),
    ),
    # 5. Excessive row scan returning large result set
    (
        "excessive_row_scan_orders",
        "SELECT id, customer_id, status, total_cents FROM orders WHERE total_cents > %s",
        lambda rng: (rng.randint(1000, 5000),),
    ),
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run benchmark SQL workload.")
    parser.add_argument("--iterations", type=int, default=15)
    parser.add_argument("--host", default=os.getenv("BENCHMARK_DB_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(os.getenv("BENCHMARK_DB_PORT", "5434")))
    parser.add_argument("--dbname", default=os.getenv("BENCHMARK_DB_NAME", "ecommerce_bench"))
    parser.add_argument("--user", default=os.getenv("BENCHMARK_DB_USER", "bench_user"))
    parser.add_argument("--password", default=os.getenv("BENCHMARK_DB_PASSWORD", "bench_pass"))
    args = parser.parse_args()

    if "bench" not in args.dbname.lower():
        raise SystemExit(f"SAFETY BLOCK: Refusing to run benchmark workload against '{args.dbname}'.")

    rng = random.Random(101)
    conn = psycopg2.connect(
        host=args.host,
        port=args.port,
        dbname=args.dbname,
        user=args.user,
        password=args.password,
    )
    conn.autocommit = True

    try:
        with conn.cursor() as cur:
            total_execs = 0
            for _ in range(args.iterations):
                for _name, sql, param_fn in WORKLOAD_QUERIES:
                    cur.execute(sql, param_fn(rng))
                    cur.fetchall()
                    total_execs += 1
            print(f"Completed {total_execs} benchmark query executions against '{args.dbname}'.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
