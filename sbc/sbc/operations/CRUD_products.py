import os
import json
import psycopg2
import httpx
from dotenv import load_dotenv
from django.shortcuts import render, redirect
from django.contrib import messages

load_dotenv()

def upload_to_supabase(path, file_bytes, content_type):
    url = f"{os.getenv('SUPABASE_URL')}/storage/v1/object/product_imgs/{path}"
    headers = {
        "Authorization": f"Bearer {os.getenv('SUPABASE_KEY')}",
        "Content-Type": content_type,
    }
    httpx.post(url, content=file_bytes, headers=headers)
    return f"{os.getenv('SUPABASE_URL')}/storage/v1/object/public/product_imgs/{path}"

def get_conn():
    return psycopg2.connect(
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT")
    )

def create_product(product_name, product_type, price, sizes, description=None, image_url=None):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO products (product_name, product_type, price, stock_quantity, description, image_url)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
            (product_name, product_type, price, sum(q for _, q in sizes), description, image_url)
        )
        product_id = cur.fetchone()[0]
        cur.executemany(
            "INSERT INTO product_sizes (product_id, size, quantity) VALUES (%s, %s, %s)",
            [(product_id, size, qty) for size, qty in sizes]
        )
    return product_id

def get_product(product_id):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM products WHERE id = %s", (product_id,))
        return cur.fetchone()

def get_product_sizes(product_id):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT size, quantity FROM product_sizes WHERE product_id = %s", (product_id,))
        return cur.fetchall()

def get_all_products(product_type=None):
    with get_conn() as conn, conn.cursor() as cur:
        if product_type:
            cur.execute("SELECT * FROM products WHERE product_type = %s", (product_type,))
        else:
            cur.execute("SELECT * FROM products")
        return cur.fetchall()

def update_product(product_id, **kwargs):
    fields = ", ".join(f"{k} = %s" for k in kwargs)
    values = list(kwargs.values()) + [product_id]
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(f"UPDATE products SET {fields} WHERE id = %s", values)

def delete_product(product_id):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM products WHERE id = %s", (product_id,))

def display_products(request):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, product_name, product_type, price, image_url, description FROM products ORDER BY created_at DESC")
        rows = cur.fetchall()

        products = []
        for row in rows:
            cur.execute("SELECT size, quantity FROM product_sizes WHERE product_id = %s", (row[0],))
            sizes = [list(s) for s in cur.fetchall()]
            cur.execute("SELECT image_url FROM product_images WHERE product_id = %s", (row[0],))
            images = [r[0] for r in cur.fetchall()]
            products.append({
                "id": row[0],
                "product_name": row[1],
                "product_type": row[2],
                "price": row[3],
                "image_url": row[4],
                "description": row[5],
                "sizes": sizes,
                "sizes_json": json.dumps(sizes),
                "images": images,
                "images_json": json.dumps(images),
            })

    return render(request, "inventory/product_display.html", {"products": products})

# Django view
def add_product(request):
    if request.method == "POST":
        try:
            raw_sizes = request.POST.getlist("sizes[]")
            raw_qtys = request.POST.getlist("quantities[]")
            sizes = [(s, int(q)) for s, q in zip(raw_sizes, raw_qtys) if s and q]

            if not sizes:
                raise ValueError("Please add at least one size and quantity.")

            product_id = create_product(
                product_name=request.POST["product_name"],
                product_type=request.POST["product_type"],
                price=request.POST["price"],
                sizes=sizes,
                description=request.POST.get("description") or None,
                image_url=None,
            )

            image_files = request.FILES.getlist("image_url")
            if image_files:
                product_name_slug = request.POST["product_name"].replace(" ", "_")
                folder = f"{product_id}_{product_name_slug}"
                image_urls = []
                for image_file in image_files:
                    path = f"{folder}/{image_file.name}"
                    public_url = upload_to_supabase(path, image_file.read(), image_file.content_type)
                    image_urls.append(public_url)

                with get_conn() as conn, conn.cursor() as cur:
                    cur.execute("UPDATE products SET image_url = %s WHERE id = %s", (image_urls[0], product_id))
                    cur.executemany(
                        "INSERT INTO product_images (product_id, image_url) VALUES (%s, %s)",
                        [(product_id, url) for url in image_urls]
                    )
            messages.success(request, "Product added successfully!")
            return redirect("add_product")
        except Exception as e:
            messages.error(request, f"Error: {e}")

    return render(request, "inventory/add_product.html")
