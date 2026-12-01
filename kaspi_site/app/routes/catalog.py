from decimal import Decimal, InvalidOperation

from flask import Blueprint, render_template, request, session

from ..auth import current_user
from ..db import get_db
from ..recommendations import get_recommendations, get_user_recommendations, recent_purchase_ids
from ..services import like_pattern
from ..shop_data import user_cart_ids

bp = Blueprint("catalog", __name__)


def fetch_categories(cur):
    cur.execute(
        "SELECT category_id, name, parent_category_id FROM categories ORDER BY category_id;"
    )
    return cur.fetchall()


SORTS = {
    "": "p.product_id",
    "price_asc": "p.price ASC, p.product_id",
    "price_desc": "p.price DESC, p.product_id",
    "rating": "COALESCE(r.avg_rating, 0) DESC, COALESCE(r.reviews, 0) DESC, p.product_id",
    "popular": "COALESCE(sold.units, 0) DESC, p.product_id",
}
SORT_LABELS = [
    ("", "По умолчанию"),
    ("popular", "Сначала популярные"),
    ("rating", "Сначала с высоким рейтингом"),
    ("price_asc", "Сначала дешёвые"),
    ("price_desc", "Сначала дорогие"),
]
RATING_CHOICES = [("", "Любой"), ("3", "от 3"), ("4", "от 4"), ("4.5", "от 4,5")]


def _number(value, minimum=0, maximum=100_000_000):
    try:
        number = Decimal(value.replace(",", ".").replace(" ", ""))
    except (InvalidOperation, AttributeError):
        return None
    if number < minimum or number > maximum:
        return None
    return number


def parse_filters(args):
    """Читает фильтры из адресной строки. Всё, что не прошло проверку, игнорируется."""
    rating = args.get("rating", "").strip()
    seller = args.get("seller", "").strip()
    sort = args.get("sort", "").strip()
    return {
        "min_price": _number(args.get("min_price", "")),
        "max_price": _number(args.get("max_price", "")),
        "in_stock": args.get("in_stock") == "1",
        "rating": _number(rating, 0, 5) if rating else None,
        "seller": int(seller) if seller.isdigit() and len(seller) < 10 else None,
        "sort": sort if sort in SORTS else "",
    }


def active_filters_count(filters):
    return sum(
        1 for key in ("min_price", "max_price", "in_stock", "rating", "seller")
        if filters[key] not in (None, False)
    )


def fetch_sellers(cur):
    cur.execute(
        """
        SELECT s.seller_id, s.company_name FROM sellers s
        WHERE EXISTS (SELECT 1 FROM products p WHERE p.seller_id = s.seller_id AND p.is_active)
        ORDER BY s.company_name;
        """
    )
    return cur.fetchall()


def fetch_products(cur, search, filters=None):
    filters = filters or parse_filters({})
    query = """
        SELECT p.product_id, p.title, p.price, p.stock_qty, p.category_id, s.company_name, p.image_url
        FROM products p
        JOIN sellers s ON s.seller_id = p.seller_id
        LEFT JOIN (
            SELECT product_id, AVG(rating) AS avg_rating, COUNT(*) AS reviews
            FROM reviews GROUP BY product_id
        ) r ON r.product_id = p.product_id
        LEFT JOIN (
            SELECT oi.product_id, SUM(oi.quantity) AS units
            FROM order_items oi JOIN orders o ON o.order_id = oi.order_id
            WHERE o.status <> 'cancelled' GROUP BY oi.product_id
        ) sold ON sold.product_id = p.product_id
        WHERE p.is_active
    """
    params = []

    if search:
        query += " AND p.title ILIKE %s"
        params.append(like_pattern(search))
    if filters["min_price"] is not None:
        query += " AND p.price >= %s"
        params.append(filters["min_price"])
    if filters["max_price"] is not None:
        query += " AND p.price <= %s"
        params.append(filters["max_price"])
    if filters["in_stock"]:
        query += " AND p.stock_qty > 0"
    if filters["rating"] is not None:
        query += " AND COALESCE(r.avg_rating, 0) >= %s"
        params.append(filters["rating"])
    if filters["seller"] is not None:
        query += " AND s.seller_id = %s"
        params.append(filters["seller"])

    cur.execute(query + " ORDER BY " + SORTS[filters["sort"]] + ";", params)
    return cur.fetchall()


def build_category_tree(categories, products, hide_empty=False):
    nodes = {
        category_id: {
            "id": category_id,
            "name": name,
            "parent_id": parent_id,
            "subcategories": [],
            "products": [],
        }
        for category_id, name, parent_id in categories
    }

    for product_id, title, price, stock_qty, category_id, seller, image in products:
        if category_id in nodes:
            nodes[category_id]["products"].append(
                {
                    "id": product_id,
                    "title": title,
                    "price": price,
                    "stock_qty": stock_qty,
                    "seller": seller,
                    "image": image,
                }
            )

    roots = []
    for node in nodes.values():
        if node["parent_id"] is None:
            roots.append(node)
        elif node["parent_id"] in nodes:
            nodes[node["parent_id"]]["subcategories"].append(node)

    if hide_empty:
        for root in roots:
            root["subcategories"] = [s for s in root["subcategories"] if s["products"]]
        roots = [r for r in roots if r["products"] or r["subcategories"]]

    return roots


HOME_RECS = 4


def home_recommendations(cur, user, just_added=None):
    if user and not user["is_admin"]:
        cart = user_cart_ids(cur, user["id"])
        if just_added:
            items = get_recommendations(cur, [just_added["id"]], limit=HOME_RECS, user_id=user["id"])
            items = [i for i in items if i["id"] not in cart] or items
            return items, True
        personal = bool(cart or recent_purchase_ids(cur, user["id"]))
        items = get_user_recommendations(cur, user["id"], cart, limit=HOME_RECS)
        return items, personal
    return get_recommendations(cur, [], limit=HOME_RECS), False


@bp.route("/")
def home():
    search = request.args.get("search", "").strip()
    filters = parse_filters(request.args)
    filtered = active_filters_count(filters) > 0 or bool(filters["sort"])
    user = current_user()
    just_added = session.pop("just_added", None) if user else None

    with get_db().cursor() as cur:
        categories = fetch_categories(cur)
        products = fetch_products(cur, search, filters)
        sellers = fetch_sellers(cur)
        recommendations, personal = ([], False) if (search or filtered) else home_recommendations(cur, user, just_added)

    return render_template(
        "index.html",
        root_categories=build_category_tree(categories, products, hide_empty=bool(search) or filtered),
        search=search,
        filters=filters,
        filters_active=active_filters_count(filters),
        filtered=filtered,
        sellers=sellers,
        sort_labels=SORT_LABELS,
        rating_choices=RATING_CHOICES,
        found=len(products),
        recommendations=recommendations,
        personal_recs=personal,
        added_title=just_added["title"] if just_added else None,
    )
