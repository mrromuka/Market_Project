import math
import re

from .constants import STATUS_CANCELLED
from .services import like_pattern
from .shop_data import find_products, products_by_ids, user_purchased_ids

DEFAULT_LIMIT = 4

RECENT_ORDERS = 3

POOL = 60

WEIGHTS_WITH_SEED = {"together": 0.30, "collaborative": 0.20, "content": 0.25, "rating": 0.13, "popular": 0.12}
WEIGHTS_NO_SEED = {"rating": 0.45, "popular": 0.55}

REASONS = {
    "ru": {
        "together": "Часто берут вместе",
        "collaborative": "Берут покупатели с похожими интересами",
        "content": "Похожий товар",
        "rating": "Высокий рейтинг",
        "popular": "Популярное",
        "value": "Выгодная цена",
    },
    "en": {
        "together": "Frequently bought together",
        "collaborative": "Customers like you also bought",
        "content": "Similar product",
        "rating": "Top rated",
        "popular": "Popular",
        "value": "Best value",
    },
    "kk": {
        "together": "Жиі бірге алады",
        "collaborative": "Ұқсас сатып алушылар таңдайды",
        "content": "Ұқсас тауар",
        "rating": "Жоғары рейтинг",
        "popular": "Танымал",
        "value": "Тиімді баға",
    },
}

REASON_TOGETHER = REASONS["ru"]["together"]
REASON_CATEGORY = REASONS["ru"]["content"]
REASON_POPULAR = REASONS["ru"]["popular"]

_STOP = {"для", "и", "с", "на", "в", "the", "for", "and", "with", "of", "gb", "гб"}
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def title_tokens(title):
    return {t for t in _TOKEN_RE.findall(title.lower()) if len(t) >= 2 and t not in _STOP}


def _signal_together(cur, seeds):
    cur.execute(
        """
        SELECT other.product_id, COUNT(DISTINCT o.order_id)
        FROM order_items mine
        JOIN orders o ON o.order_id = mine.order_id AND o.status <> %(cancelled)s
        JOIN order_items other ON other.order_id = o.order_id
        WHERE mine.product_id = ANY(%(seeds)s::int[])
          AND other.product_id <> ALL(%(seeds)s::int[])
        GROUP BY other.product_id
        ORDER BY 2 DESC
        LIMIT %(pool)s;
        """,
        {"cancelled": STATUS_CANCELLED, "seeds": seeds, "pool": POOL},
    )
    return {pid: float(n) for pid, n in cur.fetchall()}


def _signal_collaborative(cur, seeds, user_id):
    cur.execute(
        """
        WITH bought AS (
            SELECT DISTINCT o.user_id, oi.product_id
            FROM order_items oi JOIN orders o ON o.order_id = oi.order_id
            WHERE o.status <> %(cancelled)s
        ),
        sizes AS (SELECT user_id, COUNT(*) AS n FROM bought GROUP BY user_id),
        neighbors AS (
            SELECT b.user_id, COUNT(*) / SQRT(MAX(sz.n)) AS sim
            FROM bought b JOIN sizes sz ON sz.user_id = b.user_id
            WHERE b.product_id = ANY(%(seeds)s::int[])
              AND b.user_id <> %(user_id)s
            GROUP BY b.user_id
        )
        SELECT b.product_id, SUM(n.sim)
        FROM bought b JOIN neighbors n ON n.user_id = b.user_id
        WHERE b.product_id <> ALL(%(seeds)s::int[])
        GROUP BY b.product_id
        ORDER BY 2 DESC
        LIMIT %(pool)s;
        """,
        {"cancelled": STATUS_CANCELLED, "seeds": seeds, "user_id": user_id or -1, "pool": POOL},
    )
    return {pid: float(score) for pid, score in cur.fetchall()}


def _signal_content(cur, seeds):
    cur.execute(
        """
        SELECT p.product_id, p.title, p.price, p.category_id, c.parent_category_id
        FROM products p JOIN categories c ON c.category_id = p.category_id
        WHERE p.product_id = ANY(%s::int[]);
        """,
        (seeds,),
    )
    seed_rows = cur.fetchall()
    if not seed_rows:
        return {}

    seed_info = [
        {"tokens": title_tokens(t), "price": float(pr), "cat": cat, "parent": parent}
        for _, t, pr, cat, parent in seed_rows
    ]
    cats = list({s["cat"] for s in seed_info})
    parents = list({s["parent"] for s in seed_info if s["parent"] is not None})
    words = list({w for s in seed_info for w in s["tokens"] if len(w) >= 3 and not w.isdigit()})

    cur.execute(
        """
        SELECT p.product_id, p.title, p.price, p.category_id, c.parent_category_id
        FROM products p JOIN categories c ON c.category_id = p.category_id
        WHERE p.is_active AND p.stock_qty > 0
          AND p.product_id <> ALL(%(seeds)s::int[])
          AND (p.category_id = ANY(%(cats)s::int[])
               OR c.parent_category_id = ANY(%(parents)s::int[])
               OR p.title ILIKE ANY(%(patterns)s::text[]))
        LIMIT 500;
        """,
        {
            "seeds": seeds,
            "cats": cats,
            "parents": parents,
            "patterns": [like_pattern(w) for w in words],
        },
    )
    scores = {}
    for pid, title, price, cat, parent in cur.fetchall():
        tokens = title_tokens(title)
        best = 0.0
        for s in seed_info:
            score = 0.0
            if cat == s["cat"]:
                score += 1.0
            elif parent is not None and parent == s["parent"]:
                score += 0.4
            union = tokens | s["tokens"]
            if union:
                score += 0.8 * len(tokens & s["tokens"]) / len(union)
            if cat == s["cat"] and s["price"] > 0 and float(price) > 0:
                ratio = abs(math.log(float(price) / s["price"])) / math.log(4)
                score += 0.3 * max(0.0, 1 - ratio)
            best = max(best, score)
        if best > 0:
            scores[pid] = best
    return scores


def _signal_popular(cur):
    cur.execute(
        """
        SELECT oi.product_id, SUM(oi.quantity)
        FROM order_items oi JOIN orders o ON o.order_id = oi.order_id
        WHERE o.status <> %s
        GROUP BY oi.product_id
        ORDER BY 2 DESC
        LIMIT %s;
        """,
        (STATUS_CANCELLED, POOL),
    )
    return {pid: math.log1p(float(units)) for pid, units in cur.fetchall()}


def _signal_rating(cur):
    rows, _ = find_products(cur, min_reviews=1, order="rating", limit=POOL)
    return {r["id"]: max(0.0, r["rating_score"] - 3.0) for r in rows}


def _normalize(signal):
    top = max(signal.values(), default=0)
    return {k: v / top for k, v in signal.items()} if top > 0 else {}


def hybrid_scores(cur, seeds, user_id=None):
    seeds = [int(s) for s in dict.fromkeys(seeds)]
    if seeds:
        weights = WEIGHTS_WITH_SEED
        signals = {
            "together": _signal_together(cur, seeds),
            "collaborative": _signal_collaborative(cur, seeds, user_id),
            "content": _signal_content(cur, seeds),
            "rating": _signal_rating(cur),
            "popular": _signal_popular(cur),
        }
    else:
        weights = WEIGHTS_NO_SEED
        signals = {"rating": _signal_rating(cur), "popular": _signal_popular(cur)}

    parts = {}
    for name, signal in signals.items():
        for pid, value in _normalize(signal).items():
            parts.setdefault(pid, {})[name] = weights[name] * value

    result = {}
    for pid, contrib in parts.items():
        if pid in seeds:
            continue
        reason = max(contrib, key=contrib.get)
        result[pid] = (sum(contrib.values()), reason)
    return result


def _pick_diverse(ranked, items_by_id, limit, per_category):
    picked, per_cat = [], {}
    for pid in ranked:
        cat = items_by_id[pid]["category_id"]
        if per_cat.get(cat, 0) < per_category:
            picked.append(pid)
            per_cat[cat] = per_cat.get(cat, 0) + 1
        if len(picked) == limit:
            return picked
    for pid in ranked:
        if pid not in picked:
            picked.append(pid)
            if len(picked) == limit:
                break
    return picked


def recommend(cur, seeds, limit=DEFAULT_LIMIT, user_id=None, exclude=(), lang="ru"):
    exclude = set(int(e) for e in exclude) | set(int(s) for s in seeds)
    scores = hybrid_scores(cur, seeds, user_id)
    candidates = [pid for pid in sorted(scores, key=lambda p: -scores[p][0]) if pid not in exclude]

    available = {r["id"]: r for r in products_by_ids(cur, candidates[: POOL * 2], in_stock=True)}
    ranked = [pid for pid in candidates if pid in available]

    if len(ranked) < limit:
        extra, _ = find_products(
            cur, exclude_ids=list(exclude | set(ranked)), order="popular", limit=limit - len(ranked)
        )
        for item in extra:
            available[item["id"]] = item
            ranked.append(item["id"])
            scores.setdefault(item["id"], (0.0, "popular"))

    picked = _pick_diverse(ranked, available, limit, per_category=max(2, math.ceil(limit / 2)))
    labels = REASONS.get(lang, REASONS["ru"])
    return [
        {**available[pid], "score": round(scores[pid][0], 3), "reason_code": scores[pid][1],
         "reason": labels[scores[pid][1]]}
        for pid in picked
    ]


def recent_purchase_ids(cur, user_id, orders=RECENT_ORDERS):
    cur.execute(
        """
        SELECT DISTINCT oi.product_id
        FROM order_items oi
        WHERE oi.order_id IN (
            SELECT order_id FROM orders
            WHERE user_id = %s AND status <> %s
            ORDER BY order_id DESC
            LIMIT %s
        );
        """,
        (user_id, STATUS_CANCELLED, orders),
    )
    return [row[0] for row in cur.fetchall()]


def get_recommendations(cur, product_ids, limit=DEFAULT_LIMIT, user_id=None):
    return recommend(cur, list(product_ids), limit=limit, user_id=user_id)


def get_user_recommendations(cur, user_id, cart_ids=(), limit=DEFAULT_LIMIT, lang="ru"):
    seed = list(dict.fromkeys([*cart_ids, *recent_purchase_ids(cur, user_id)]))
    return recommend(cur, seed, limit=limit, user_id=user_id, exclude=cart_ids, lang=lang)


def category_affinity(cur, user_id, cart_ids=()):
    ids = list(dict.fromkeys([*cart_ids, *user_purchased_ids(cur, user_id)]))
    if not ids:
        return {}
    weights = {}
    for item in products_by_ids(cur, ids):
        weights[item["category_id"]] = weights.get(item["category_id"], 0) + 1
        if item["parent_category_id"] is not None:
            weights[item["parent_category_id"]] = weights.get(item["parent_category_id"], 0) + 0.5
    top = max(weights.values())
    return {k: v / top for k, v in weights.items()}


def rank_candidates(items, affinity=None, prefer=None, personal=None):
    if not items:
        return []
    affinity = affinity or {}
    personal = _normalize({k: v[0] for k, v in (personal or {}).items()})
    max_sold = max(math.log1p(i["sold"]) for i in items) or 1
    prices = [float(i["price"]) for i in items]
    lo, hi = min(prices), max(prices)

    ranked = []
    for item in items:
        rating = max(0.0, item["rating_score"] - 3.0) / 2.0
        popular = math.log1p(item["sold"]) / max_sold
        mine = max(personal.get(item["id"], 0.0),
                   affinity.get(item["category_id"], 0.0) * 0.6,
                   affinity.get(item["parent_category_id"], 0.0) * 0.4)
        parts = {"rating": 0.45 * rating, "popular": 0.35 * popular, "collaborative": 0.20 * mine}
        if prefer == "value" and hi > lo:
            parts["value"] = 0.25 * (hi - float(item["price"])) / (hi - lo)
        reason = max(parts, key=parts.get)
        ranked.append({**item, "score": round(sum(parts.values()), 3),
                       "reason_code": reason})
    ranked.sort(key=lambda i: (-i["score"], i["id"]))
    return ranked
