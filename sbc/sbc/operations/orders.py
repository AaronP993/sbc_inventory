import os
import json
import psycopg2
from dotenv import load_dotenv
from django.shortcuts import render
from django.http import JsonResponse

load_dotenv()

def get_conn():
    return psycopg2.connect(
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT")
    )

def orders(request):
    if request.method == "POST":
        try:
            data = json.loads(request.body)
            order_id = data["order_id"]
            field = data["field"]  # "payment_status" or "order_status"
            value = data["value"]

            allowed = {
                "payment_status": ["pending", "paid", "confirmed"],
                "order_status": ["pending", "confirmed", "cancelled"],
            }
            if field not in allowed or value not in allowed[field]:
                return JsonResponse({"success": False, "error": "Invalid field or value."})

            with get_conn() as conn, conn.cursor() as cur:
                cur.execute(f"UPDATE orders SET {field} = %s WHERE id = %s", (value, order_id))

                # Deduct stock for delivery orders when confirmed
                should_deduct = (
                    (field == "payment_status" and value == "paid") or
                    (field == "order_status" and value == "confirmed")
                )
                if should_deduct:
                    cur.execute("SELECT order_type, payment_method FROM orders WHERE id = %s", (order_id,))
                    row = cur.fetchone()
                    order_type, payment_method = row

                    if order_type == "delivery":
                        if field == "payment_status" and value == "paid" and payment_method in ("gcash", "maribank", "gotyme"):
                            cur.execute("""
                                UPDATE product_sizes SET quantity = quantity - o.quantity
                                FROM orders o
                                WHERE product_sizes.product_id = o.product_id
                                AND product_sizes.size = o.size
                                AND o.id = %s
                            """, (order_id,))
                            cur.execute("""
                                UPDATE products SET stock_quantity = stock_quantity - o.quantity
                                FROM orders o
                                WHERE products.id = o.product_id AND o.id = %s
                            """, (order_id,))
                        elif field == "order_status" and value == "confirmed" and payment_method == "cod":
                            cur.execute("""
                                UPDATE product_sizes SET quantity = quantity - o.quantity
                                FROM orders o
                                WHERE product_sizes.product_id = o.product_id
                                AND product_sizes.size = o.size
                                AND o.id = %s
                            """, (order_id,))
                            cur.execute("""
                                UPDATE products SET stock_quantity = stock_quantity - o.quantity
                                FROM orders o
                                WHERE products.id = o.product_id AND o.id = %s
                            """, (order_id,))

            return JsonResponse({"success": True})
        except Exception as e:
            return JsonResponse({"success": False, "error": str(e)})

    # GET - fetch all orders
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT id, product_name, product_type, size, quantity, price, total_amount,
                   customer_name, contact_number, order_type, delivery_app,
                   receiver_name, receiver_contact, receiver_address,
                   payment_method, payment_proof_url, payment_status, order_status, created_at
            FROM orders ORDER BY created_at DESC
        """)
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, row)) for row in cur.fetchall()]

    return render(request, "inventory/orders.html", {"orders": rows})
