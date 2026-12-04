"""
Configurable synthetic e-commerce data generator for the QueryDoctor benchmark PostgreSQL instance.
Safety: Refuses to run against any database whose name does not include 'bench'.
"""
import argparse
import os
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
import psycopg2
import psycopg2.extras

PRESETS = {
    "small": {"customers": 2000, "products": 500, "orders": 10000},
    "medium": {"customers": 15000, "products": 2500, "orders": 75000},
    "large": {"customers": 50000, "products": 10000, "orders": 250000},
}

CITIES = ["Mumbai", "Bengaluru", "Delhi", "Hyderabad", "Pune", "Chennai", "Kolkata", "Ahmedabad"]
TIERS = ["standard", "silver", "gold", "platinum"]
CATEGORIES = ["electronics", "apparel", "home", "beauty", "books", "sports", "gourmet", "toys"]
STATUSES = ["pending", "paid", "shipped", "delivered", "cancelled", "refunded"]
PROVIDERS = ["stripe", "razorpay", "upi", "netbanking"]
WAREHOUSES = ["BOM-01", "BLR-01", "DEL-01", "HYD-01"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic e-commerce benchmark data.")
    parser.add_argument("--size", choices=PRESETS.keys(), default="small")
    parser.add_argument("--host", default=os.getenv("BENCHMARK_DB_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(os.getenv("BENCHMARK_DB_PORT", "5434")))
    parser.add_argument("--dbname", default=os.getenv("BENCHMARK_DB_NAME", "ecommerce_bench"))
    parser.add_argument("--user", default=os.getenv("BENCHMARK_DB_USER", "bench_user"))
    parser.add_argument("--password", default=os.getenv("BENCHMARK_DB_PASSWORD", "bench_pass"))
    args = parser.parse_args()

    if "bench" not in args.dbname.lower():
        raise SystemExit(
            f"SAFETY BLOCK: Refusing to run destructive benchmark seed on non-benchmark DB '{args.dbname}'."
        )

    cfg = PRESETS[args.size]
    rng = random.Random(42)
    now = datetime.now(timezone.utc)

    conn = psycopg2.connect(
        host=args.host,
        port=args.port,
        dbname=args.dbname,
        user=args.user,
        password=args.password,
    )
    conn.autocommit = False

    try:
        with conn.cursor() as cur:
            schema_sql = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
            cur.execute(schema_sql)
            cur.execute(
                "TRUNCATE transactions, payments, order_items, orders, inventory, products, customers RESTART IDENTITY CASCADE"
            )

            # 1. Customers
            customers = [
                (
                    f"customer{i}@example.com",
                    f"Customer {i}",
                    rng.choice(TIERS),
                    rng.choice(CITIES),
                    now - timedelta(days=rng.randint(0, 730)),
                )
                for i in range(1, cfg["customers"] + 1)
            ]
            psycopg2.extras.execute_values(
                cur,
                "INSERT INTO customers (email, full_name, tier, city, created_at) VALUES %s",
                customers,
                page_size=2000,
            )

            # 2. Products
            products = [
                (
                    f"SKU-{i:06d}",
                    f"Artisan Product {i} {rng.choice(['Pro', 'Lite', 'Max', 'Classic'])}",
                    rng.choice(CATEGORIES),
                    rng.randint(299, 99999),
                    rng.random() > 0.05,
                    now - timedelta(days=rng.randint(0, 500)),
                )
                for i in range(1, cfg["products"] + 1)
            ]
            psycopg2.extras.execute_values(
                cur,
                "INSERT INTO products (sku, name, category, price_cents, active, created_at) VALUES %s",
                products,
                page_size=2000,
            )

            # 3. Inventory
            inventory = [
                (p_id, rng.choice(WAREHOUSES), rng.randint(0, 500), now)
                for p_id in range(1, cfg["products"] + 1)
            ]
            psycopg2.extras.execute_values(
                cur,
                "INSERT INTO inventory (product_id, warehouse_code, quantity_available, updated_at) VALUES %s",
                inventory,
                page_size=2000,
            )

            # 4. Orders
            orders = [
                (
                    rng.randint(1, cfg["customers"]),
                    rng.choice(STATUSES),
                    rng.randint(500, 150000),
                    rng.choice(CITIES),
                    now - timedelta(days=rng.randint(0, 365), seconds=rng.randint(0, 86400)),
                )
                for _ in range(cfg["orders"])
            ]
            psycopg2.extras.execute_values(
                cur,
                "INSERT INTO orders (customer_id, status, total_cents, shipping_city, created_at) VALUES %s",
                orders,
                page_size=2000,
            )

            # 5. Order items (2 items per order)
            order_items = []
            for order_id in range(1, cfg["orders"] + 1):
                for _ in range(rng.randint(1, 3)):
                    order_items.append(
                        (order_id, rng.randint(1, cfg["products"]), rng.randint(1, 5), rng.randint(299, 50000))
                    )
            psycopg2.extras.execute_values(
                cur,
                "INSERT INTO order_items (order_id, product_id, quantity, unit_price_cents) VALUES %s",
                order_items,
                page_size=3000,
            )

            # 6. Payments & Transactions
            payments = [
                (
                    order_id,
                    rng.choice(PROVIDERS),
                    rng.choice(["captured", "failed", "refunded"]),
                    rng.randint(500, 150000),
                    now - timedelta(days=rng.randint(0, 365)),
                )
                for order_id in range(1, cfg["orders"] + 1)
            ]
            psycopg2.extras.execute_values(
                cur,
                "INSERT INTO payments (order_id, provider, status, amount_cents, paid_at) VALUES %s",
                payments,
                page_size=2000,
            )

            transactions = [
                (
                    rng.randint(1, cfg["customers"]),
                    order_id,
                    rng.choice(["charge", "refund", "adjustment"]),
                    rng.randint(500, 150000),
                    f"Settlement batch ref #{order_id}",
                    now - timedelta(days=rng.randint(0, 365)),
                )
                for order_id in range(1, cfg["orders"] + 1)
            ]
            psycopg2.extras.execute_values(
                cur,
                "INSERT INTO transactions (customer_id, payment_id, tx_type, amount_cents, reference_note, created_at) VALUES %s",
                transactions,
                page_size=2000,
            )

            cur.execute("ANALYZE")
        conn.commit()
        print(
            f"Seeded '{args.dbname}' ({args.size}): {cfg['customers']} customers, "
            f"{cfg['products']} products, {cfg['orders']} orders, {len(order_items)} order_items."
        )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
