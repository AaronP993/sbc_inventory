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

def upload_proof(path, file_bytes, content_type):
    import httpx
    url = f"{os.getenv('SUPABASE_URL')}/storage/v1/object/payment_proofs/{path}"
    headers = {
        "Authorization": f"Bearer {os.getenv('SUPABASE_KEY')}",
        "Content-Type": content_type,
    }
    httpx.post(url, content=file_bytes, headers=headers)
    return f"{os.getenv('SUPABASE_URL')}/storage/v1/object/public/payment_proofs/{path}"

def orders(request):
    if request.method == "POST":
        try:
            # Exchange uses FormData; status updates use JSON
            if request.content_type and 'multipart' in request.content_type:
                data = request.POST
                action = data.get('action', 'update_status')
            else:
                data = json.loads(request.body)
                action = data.get('action', 'update_status')

            with get_conn() as conn, conn.cursor() as cur:

                # --- Exchange action ---
                if action == "exchange":
                    orig_id = int(data.get("order_id"))
                    new_product_id = data.get("new_product_id")
                    new_product_name = data.get("new_product_name")
                    new_product_type = data.get("new_product_type")
                    new_size = data.get("new_size")
                    new_price = float(data.get("new_price"))
                    price_difference = float(data.get("price_difference", 0))

                    # Fetch original order
                    cur.execute("""
                        SELECT product_id, size, quantity, customer_name, contact_number,
                               order_type, delivery_app, receiver_name, receiver_contact,
                               receiver_address, payment_method
                        FROM orders WHERE id = %s
                    """, (orig_id,))
                    orig = cur.fetchone()
                    (orig_product_id, orig_size, qty, customer_name, contact_number,
                     order_type, delivery_app, receiver_name, receiver_contact,
                     receiver_address, payment_method) = orig

                    # Restock original item
                    cur.execute(
                        "UPDATE product_sizes SET quantity = quantity + %s WHERE product_id = %s AND size = %s",
                        (qty, orig_product_id, orig_size)
                    )
                    cur.execute(
                        "UPDATE products SET stock_quantity = stock_quantity + %s WHERE id = %s",
                        (qty, orig_product_id)
                    )

                    # Mark original as returned
                    cur.execute(
                        "UPDATE orders SET delivery_status = 'returned' WHERE id = %s",
                        (orig_id,)
                    )

                    # Deduct new item
                    cur.execute(
                        "UPDATE product_sizes SET quantity = quantity - %s WHERE product_id = %s AND size = %s",
                        (qty, new_product_id, new_size)
                    )
                    cur.execute(
                        "UPDATE products SET stock_quantity = stock_quantity - %s WHERE id = %s",
                        (qty, new_product_id)
                    )

                    # Create exchange order
                    new_total = new_price * qty
                    cur.execute("SELECT total_amount FROM orders WHERE id = %s", (orig_id,))
                    orig_total = float(cur.fetchone()[0])
                    cur.execute("""
                        INSERT INTO orders (
                            product_id, product_name, product_type, size, quantity,
                            price, total_amount, discount, final_amount,
                            customer_name, contact_number, order_type,
                            delivery_app, receiver_name, receiver_contact, receiver_address,
                            payment_method, payment_status, order_status,
                            delivery_status, is_exchange, exchange_ref, price_difference
                        ) VALUES (%s,%s,%s,%s,%s,%s,%s,0,%s,%s,%s,%s,%s,%s,%s,%s,%s,'paid','confirmed','out_for_delivery',TRUE,%s,%s)
                        RETURNING id
                    """, (
                        new_product_id, new_product_name, new_product_type, new_size, qty,
                        new_price, new_total, orig_total + price_difference,
                        customer_name, contact_number, order_type,
                        delivery_app, receiver_name, receiver_contact, receiver_address,
                        payment_method, orig_id, price_difference
                    ))
                    new_order_id = cur.fetchone()[0]

                    # Upload diff payment proof if provided
                    proof_file = request.FILES.get('diff_proof')
                    if proof_file and price_difference > 0:
                        slug = customer_name.replace(' ', '_')
                        path = f"exchange_{new_order_id}_{slug}/{proof_file.name}"
                        proof_url = upload_proof(path, proof_file.read(), proof_file.content_type)
                        cur.execute("UPDATE orders SET payment_proof_url = %s WHERE id = %s", (proof_url, new_order_id))

                    return JsonResponse({"success": True, "new_order_id": new_order_id})

                # --- Status update action ---
                order_id = data["order_id"]
                field = data["field"]
                value = data["value"]

                allowed = {
                    "payment_status": ["pending", "paid", "confirmed"],
                    "order_status": ["pending", "confirmed", "cancelled"],
                    "delivery_status": ["pending", "out_for_delivery", "delivered", "return_requested", "returned", "exchanged"],
                }
                if field not in allowed or value not in allowed[field]:
                    return JsonResponse({"success": False, "error": "Invalid field or value."})

                # Fetch current state BEFORE updating
                cur.execute("SELECT order_type, payment_method, payment_status, order_status FROM orders WHERE id = %s", (order_id,))
                order_type, payment_method, cur_payment, cur_order = cur.fetchone()

                cur.execute(f"UPDATE orders SET {field} = %s WHERE id = %s", (value, order_id))

                # Deduct stock for delivery orders when payment confirmed
                if field == "payment_status" and value == "paid" and cur_payment != "paid":
                    if order_type == "delivery" and payment_method in ("gcash", "maribank", "gotyme"):
                        cur.execute("""
                            UPDATE product_sizes ps SET quantity = ps.quantity - o.quantity
                            FROM orders o WHERE ps.product_id = o.product_id
                            AND ps.size = o.size AND o.id = %s
                        """, (order_id,))
                        cur.execute("""
                            UPDATE products SET stock_quantity = stock_quantity - o.quantity
                            FROM orders o WHERE products.id = o.product_id AND o.id = %s
                        """, (order_id,))

                if field == "order_status" and value == "confirmed" and cur_order != "confirmed":
                    if order_type == "delivery" and payment_method == "cod":
                        cur.execute("""
                            UPDATE product_sizes ps SET quantity = ps.quantity - o.quantity
                            FROM orders o WHERE ps.product_id = o.product_id
                            AND ps.size = o.size AND o.id = %s
                        """, (order_id,))
                        cur.execute("""
                            UPDATE products SET stock_quantity = stock_quantity - o.quantity
                            FROM orders o WHERE products.id = o.product_id AND o.id = %s
                        """, (order_id,))

            return JsonResponse({"success": True})
        except Exception as e:
            return JsonResponse({"success": False, "error": str(e)})

    # GET - fetch all orders and products for exchange modal
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT id, product_name, product_type, size, quantity, price, total_amount, discount, final_amount,
                   customer_name, contact_number, order_type, delivery_app,
                   receiver_name, receiver_contact, receiver_address,
                   payment_method, payment_proof_url, payment_status, order_status,
                   delivery_status, is_exchange, exchange_ref, price_difference, created_at
            FROM orders ORDER BY created_at DESC
        """)
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, row)) for row in cur.fetchall()]

        # Fetch products + sizes for exchange modal
        cur.execute("SELECT id, product_name, product_type, price FROM products ORDER BY product_name")
        products = [{"id": str(r[0]), "name": r[1], "type": r[2], "price": float(r[3])} for r in cur.fetchall()]

        cur.execute("SELECT product_id, size, quantity FROM product_sizes WHERE quantity > 0")
        sizes_raw = cur.fetchall()

    sizes_map = {}
    for pid, size, qty in sizes_raw:
        key = str(pid)
        if key not in sizes_map:
            sizes_map[key] = []
        sizes_map[key].append({"size": size, "qty": qty})

    return render(request, "inventory/orders.html", {
        "orders": rows,
        "products_json": json.dumps(products),
        "sizes_json": json.dumps(sizes_map),
    })
