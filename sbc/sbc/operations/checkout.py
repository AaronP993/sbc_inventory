import os
import json
import httpx
from django.shortcuts import render
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from dotenv import load_dotenv
import psycopg2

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
    url = f"{os.getenv('SUPABASE_URL')}/storage/v1/object/payment_proofs/{path}"
    headers = {
        "Authorization": f"Bearer {os.getenv('SUPABASE_KEY')}",
        "Content-Type": content_type,
    }
    httpx.post(url, content=file_bytes, headers=headers)
    return f"{os.getenv('SUPABASE_URL')}/storage/v1/object/public/payment_proofs/{path}"

def checkout(request):
    if request.method == "GET":
        return render(request, "inventory/checkout.html")

    try:
        cart = json.loads(request.POST.get("cart", "[]"))
        if not cart:
            return JsonResponse({"success": False, "error": "Cart is empty."})

        customer_name = request.POST["customer_name"]
        contact_number = request.POST["contact_number"]
        order_type = request.POST["order_type"]
        payment_method = request.POST["payment_method"]

        delivery_app = request.POST.get("delivery_app") or None
        receiver_name = request.POST.get("receiver_name") or None
        receiver_contact = request.POST.get("receiver_contact") or None
        receiver_address = request.POST.get("receiver_address") or None

        discount = float(request.POST.get("discount", 0))
        final_amount_total = float(request.POST.get("final_amount", 0))

        with get_conn() as conn, conn.cursor() as cur:
            order_ids = []
            # Distribute discount proportionally across items
            subtotal = sum(float(item["price"]) * int(item["qty"]) for item in cart)
            for item in cart:
                item_total = float(item["price"]) * int(item["qty"])
                item_discount = round((item_total / subtotal) * discount, 2) if subtotal > 0 else 0
                item_final = item_total - item_discount
                payment_status = 'paid' if order_type == 'walk-in' else 'pending'
                order_status = 'confirmed' if order_type == 'walk-in' else 'pending'

                cur.execute("""
                    INSERT INTO orders (
                        product_id, product_name, product_type, size, quantity,
                        price, total_amount, discount, final_amount, customer_name, contact_number,
                        order_type, delivery_app, receiver_name, receiver_contact, receiver_address,
                        payment_method, payment_status, order_status
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    RETURNING id
                """, (
                    item["id"], item["name"], item["type"], item["size"], item["qty"],
                    item["price"], item_total, item_discount, item_final, customer_name, contact_number,
                    order_type, delivery_app, receiver_name, receiver_contact, receiver_address,
                    payment_method, payment_status, order_status
                ))
                order_id = cur.fetchone()[0]
                order_ids.append(order_id)

                # Deduct stock immediately for walk-in orders only
                if order_type == "walk-in":
                    cur.execute(
                        "UPDATE product_sizes SET quantity = quantity - %s WHERE product_id = %s AND size = %s",
                        (item["qty"], item["id"], item["size"])
                    )
                    cur.execute(
                        "UPDATE products SET stock_quantity = stock_quantity - %s WHERE id = %s",
                        (item["qty"], item["id"])
                    )

            # Upload payment proof if provided
            proof_file = request.FILES.get("payment_proof")
            if proof_file and order_ids:
                slug = customer_name.replace(" ", "_")
                folder = f"{order_ids[0]}_{slug}_{contact_number}"
                path = f"{folder}/{proof_file.name}"
                proof_url = upload_proof(path, proof_file.read(), proof_file.content_type)
                cur.execute(
                    "UPDATE orders SET payment_proof_url = %s WHERE id = ANY(%s)",
                    (proof_url, order_ids)
                )

        return JsonResponse({"success": True})

    except Exception as e:
        return JsonResponse({"success": False, "error": str(e)})
