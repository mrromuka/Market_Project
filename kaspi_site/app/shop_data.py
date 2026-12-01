from .constants import STATUS_CANCELLED
from .services import like_pattern

MAX_LIMIT = 50

BAYES_WEIGHT = 3

MIN_REVIEWS_FOR_TOP = 2

ORDERS = {
    "relevance": "x.match DESC, x.rating_score DESC, x.units DESC, x.product_id",
    "price_asc": "x.price ASC, x.rating_score DESC, x.product_id",
    "price_desc": "x.price DESC, x.rating_score DESC, x.product_id",
    "popular": "x.units DESC, x.orders DESC, x.rating_score DESC, x.product_id",
    "rating": "x.rating_score DESC, x.reviews DESC, x.units DESC, x.product_id",
}

_PRODUCTS_SQL = """
WITH g AS (SELECT COALESCE(AVG(rating), 0) AS mean FROM reviews)
SELECT x.*, COUNT(*) OVER () AS total
FROM (
    SELECT p.product_id, p.title, p.price, p.stock_qty,
           c.category_id, c.name AS category, c.parent_category_id,
           s.seller_id, s.company_name,
           r.avg_rating,
           COALESCE(r.reviews, 0) AS reviews,
           COALESCE(sold.units, 0) AS units,
           COALESCE(sold.orders, 0) AS orders,
           CASE WHEN r.reviews IS NULL THEN 0
                ELSE (r.sum_rating + %(bayes_w)s * g.mean) / (r.reviews + %(bayes_w)s)
           END AS rating_score,
           (SELECT COUNT(*) FROM unnest(%(patterns)s::text[]) AS pat
             WHERE p.title ILIKE pat OR c.name ILIKE pat OR s.company_name ILIKE pat) AS match,
           p.image_url AS image
    FROM products p
    JOIN sellers s ON s.seller_id = p.seller_id
    JOIN categories c ON c.category_id = p.category_id
    CROSS JOIN g
    LEFT JOIN (
        SELECT product_id, AVG(rating) AS avg_rating, SUM(rating) AS sum_rating, COUNT(*) AS reviews
        FROM reviews GROUP BY product_id
    ) r ON r.product_id = p.product_id
    LEFT JOIN (
        SELECT oi.product_id, SUM(oi.quantity) AS units, COUNT(DISTINCT oi.order_id) AS orders
        FROM order_items oi JOIN orders o ON o.order_id = oi.order_id
        WHERE o.status <> %(cancelled)s
        GROUP BY oi.product_id
    ) sold ON sold.product_id = p.product_id
    WHERE {where}
) x
WHERE x.match >= %(min_match)s AND x.reviews >= %(min_reviews)s
ORDER BY {order}
LIMIT %(limit)s;
"""

_COLUMNS = (
    "id", "title", "price", "stock_qty", "category_id", "category", "parent_category_id",
    "seller_id", "seller", "avg_rating", "reviews", "sold", "orders", "rating_score", "match", "image", "total",
)


def _row_to_product(row):
    item = dict(zip(_COLUMNS, row))
    avg = item.pop("avg_rating")
    item["rating"] = round(float(avg), 1) if avg is not None else None
    item["rating_score"] = float(item["rating_score"] or 0)
    return item


def find_products(
    cur,
    *,
    patterns=(),
    category_ids=None,
    seller_ids=None,
    product_ids=None,
    exclude_ids=None,
    price_min=None,
    price_max=None,
    in_stock=True,
    min_reviews=0,
    order="relevance",
    limit=8,
):
    where = ["p.is_active"]
    params = {
        "cancelled": STATUS_CANCELLED,
        "bayes_w": BAYES_WEIGHT,
        "patterns": list(patterns),
        "min_match": 1 if patterns else 0,
        "min_reviews": int(min_reviews),
        "limit": max(1, min(int(limit), MAX_LIMIT)),
    }
    if in_stock:
        where.append("p.stock_qty > 0")
    if category_ids is not None:
        where.append("p.category_id = ANY(%(category_ids)s::int[])")
        params["category_ids"] = [int(i) for i in category_ids]
    if seller_ids is not None:
        where.append("p.seller_id = ANY(%(seller_ids)s::int[])")
        params["seller_ids"] = [int(i) for i in seller_ids]
    if product_ids is not None:
        where.append("p.product_id = ANY(%(product_ids)s::int[])")
        params["product_ids"] = [int(i) for i in product_ids]
    if exclude_ids:
        where.append("p.product_id <> ALL(%(exclude_ids)s::int[])")
        params["exclude_ids"] = [int(i) for i in exclude_ids]
    if price_min is not None:
        where.append("p.price >= %(price_min)s")
        params["price_min"] = price_min
    if price_max is not None:
        where.append("p.price <= %(price_max)s")
        params["price_max"] = price_max

    query = _PRODUCTS_SQL.format(where=" AND ".join(where), order=ORDERS.get(order, ORDERS["relevance"]))
    cur.execute(query, params)
    rows = [_row_to_product(r) for r in cur.fetchall()]
    total = rows[0]["total"] if rows else 0
    return rows, total


def products_by_ids(cur, ids, in_stock=False):
    ids = [int(i) for i in dict.fromkeys(ids)]
    if not ids:
        return []
    rows, _ = find_products(cur, product_ids=ids, in_stock=in_stock, limit=len(ids))
    by_id = {r["id"]: r for r in rows}
    return [by_id[i] for i in ids if i in by_id]


def text_patterns(words):
    patterns = []
    for word in words:
        word = word.lower()
        if len(word) >= 6 and word.isalpha():
            word = word[: max(5, len(word) - 2)]
        elif len(word) == 5 and word.isalpha():
            word = word[:4]
        patterns.append(like_pattern(word))
    return list(dict.fromkeys(patterns))


def load_categories(cur):
    cur.execute(
        """
        SELECT c.category_id, c.name, c.parent_category_id,
               (SELECT COUNT(*) FROM products p WHERE p.category_id = c.category_id AND p.is_active)
        FROM categories c ORDER BY c.category_id;
        """
    )
    return [{"id": r[0], "name": r[1], "parent_id": r[2], "products": r[3]} for r in cur.fetchall()]


def with_descendants(categories, ids):
    children = {}
    for c in categories:
        children.setdefault(c["parent_id"], []).append(c["id"])
    result, stack = [], list(ids)
    while stack:
        cid = stack.pop()
        if cid in result:
            continue
        result.append(cid)
        stack.extend(children.get(cid, []))
    return result


def load_sellers(cur):
    cur.execute(
        """
        SELECT s.seller_id, s.company_name
        FROM sellers s
        WHERE EXISTS (SELECT 1 FROM products p WHERE p.seller_id = s.seller_id AND p.is_active)
        ORDER BY s.seller_id;
        """
    )
    return [{"id": r[0], "name": r[1]} for r in cur.fetchall()]


def catalog_overview(cur):
    cur.execute(
        """
        SELECT COUNT(*), COUNT(*) FILTER (WHERE stock_qty > 0), MIN(price), MAX(price)
        FROM products WHERE is_active;
        """
    )
    total, in_stock, price_min, price_max = cur.fetchone()
    return {"total": total, "in_stock": in_stock, "price_min": price_min, "price_max": price_max}


def user_cart_ids(cur, user_id):
    cur.execute(
        """
        SELECT ci.product_id
        FROM carts c JOIN cart_items ci ON ci.cart_id = c.cart_id
        WHERE c.user_id = %s ORDER BY ci.cart_item_id;
        """,
        (user_id,),
    )
    return [r[0] for r in cur.fetchall()]


def user_purchased_ids(cur, user_id, limit=30):
    cur.execute(
        """
        SELECT oi.product_id
        FROM order_items oi JOIN orders o ON o.order_id = oi.order_id
        WHERE o.user_id = %s AND o.status <> %s
        GROUP BY oi.product_id
        ORDER BY MAX(o.order_id) DESC
        LIMIT %s;
        """,
        (user_id, STATUS_CANCELLED, limit),
    )
    return [r[0] for r in cur.fetchall()]
