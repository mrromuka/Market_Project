from flask import Blueprint, jsonify, redirect, render_template, request, url_for

from ..auth import current_user, login_required, safe_next_url
from ..db import get_db

bp = Blueprint("favorites", __name__)


@bp.route("/favorites")
@login_required
def show():
    user = current_user()
    with get_db().cursor() as cur:
        cur.execute(
            """
            SELECT p.product_id, p.title, p.price, p.stock_qty, s.company_name, p.image_url
            FROM favorites f
            JOIN products p ON p.product_id = f.product_id
            JOIN sellers s ON s.seller_id = p.seller_id
            WHERE f.user_id = %s AND p.is_active
            ORDER BY f.created_at DESC;
            """,
            (user["id"],),
        )
        items = [
            {"id": r[0], "title": r[1], "price": r[2], "stock_qty": r[3], "seller": r[4], "image": r[5]}
            for r in cur.fetchall()
        ]
    return render_template("favorites.html", items=items)


@bp.route("/favorites/toggle/<int:product_id>", methods=["POST"])
def toggle(product_id):
    wants_json = request.headers.get("X-Requested-With") == "fetch"
    user = current_user()
    next_url = safe_next_url(request.form.get("next")) or url_for("favorites.show")

    if user is None:
        login_url = url_for("account.login", next=next_url)
        if wants_json:
            return jsonify(error="login", login_url=login_url), 401
        return redirect(login_url)
    if user["is_admin"]:
        if wants_json:
            return jsonify(error="forbidden"), 403
        return redirect(next_url)

    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM products WHERE product_id = %s AND is_active;", (product_id,))
        if cur.fetchone() is None:
            if wants_json:
                return jsonify(error="not_found"), 404
            return redirect(next_url)

        cur.execute(
            "DELETE FROM favorites WHERE user_id = %s AND product_id = %s RETURNING 1;",
            (user["id"], product_id),
        )
        active = cur.fetchone() is None
        if active:
            cur.execute(
                "INSERT INTO favorites (user_id, product_id) VALUES (%s, %s) ON CONFLICT DO NOTHING;",
                (user["id"], product_id),
            )
        cur.execute("SELECT COUNT(*) FROM favorites WHERE user_id = %s;", (user["id"],))
        count = cur.fetchone()[0]
    conn.commit()

    if wants_json:
        return jsonify(active=active, count=count)
    return redirect(next_url)
