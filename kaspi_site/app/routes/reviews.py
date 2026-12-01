from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ..auth import current_user, current_user_id, login_required
from ..db import get_db, next_id
from ..recommendations import get_recommendations

bp = Blueprint("reviews", __name__)

MIN_RATING = 1
MAX_RATING = 5
MAX_COMMENT = 1000


@bp.route("/reviews/<int:product_id>")
def show(product_id):
    user = current_user()
    with get_db().cursor() as cur:
        cur.execute(
            """
            SELECT p.title, p.price, s.company_name, p.is_active, p.stock_qty
            FROM products p JOIN sellers s ON s.seller_id = p.seller_id
            WHERE p.product_id = %s;
            """,
            (product_id,),
        )
        product = cur.fetchone()
        if product is None:
            abort(404)

        cur.execute(
            """
            SELECT r.review_id, u.full_name, r.rating, r.comment, r.user_id
            FROM reviews r
            JOIN users u ON r.user_id = u.user_id
            WHERE r.product_id = %s
            ORDER BY r.review_id DESC;
            """,
            (product_id,),
        )
        reviews = [
            {"review_id": review_id, "full_name": full_name, "rating": rating, "comment": comment,
             "mine": bool(user) and author_id == user["id"]}
            for review_id, full_name, rating, comment, author_id in cur.fetchall()
        ]

        similar = [
            {**s, "base_id": product_id}
            for s in get_recommendations(cur, [product_id], user_id=user["id"] if user else None)
        ]

    average = round(sum(r["rating"] for r in reviews) / len(reviews), 1) if reviews else None
    my_review = next((r for r in reviews if r["mine"]), None)
    product = {
        "title": product[0], "price": product[1], "seller": product[2],
        "is_active": product[3], "stock_qty": product[4],
    }

    return render_template(
        "reviews.html", reviews=reviews,
        product_id=product_id,
        product=product,
        average=average,
        similar=similar,
        my_review=my_review,
    )


@bp.route("/review/<int:product_id>", methods=["POST"])
@login_required
def add(product_id):
    rating = request.form.get("rating", type=int)
    comment = request.form.get("comment", "").strip()[:MAX_COMMENT]

    if rating is None or not MIN_RATING <= rating <= MAX_RATING:
        flash("Выберите оценку от 1 до 5.", "error")
        return redirect(url_for("reviews.show", product_id=product_id))
    if not comment:
        flash("Напишите пару слов о товаре.", "error")
        return redirect(url_for("reviews.show", product_id=product_id))

    user_id = current_user_id()
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM products WHERE product_id = %s;", (product_id,))
        if cur.fetchone() is None:
            abort(404)

        cur.execute(
            "SELECT review_id FROM reviews WHERE user_id = %s AND product_id = %s ORDER BY review_id LIMIT 1;",
            (user_id, product_id),
        )
        existing = cur.fetchone()
        if existing:
            cur.execute(
                "UPDATE reviews SET rating = %s, comment = %s WHERE review_id = %s;",
                (rating, comment, existing[0]),
            )
            message = "Ваш отзыв обновлён."
        else:
            cur.execute(
                """
                INSERT INTO reviews (review_id, user_id, product_id, rating, comment)
                VALUES (%s, %s, %s, %s, %s);
                """,
                (next_id(cur, "reviews", "review_id"), user_id, product_id, rating, comment),
            )
            message = "Спасибо за отзыв!"
    conn.commit()

    flash(message, "success")
    return redirect(url_for("reviews.show", product_id=product_id))
