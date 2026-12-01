import re
import threading
import time
from collections import defaultdict, deque

from flask import Blueprint, current_app, jsonify, request, session, url_for
from werkzeug.exceptions import HTTPException

from ai import intents as nlu
from ai.cloud import CloudError, cloud, local

from .. import agent, assistant
from ..auth import csrf_token, current_user
from ..db import close_db, get_db
from ..services import money

bp = Blueprint("ai", __name__, url_prefix="/api/assistant")

MAX_MESSAGE = 500
RATE_LIMIT = 20
RATE_WINDOW = 60

_hits = defaultdict(deque)
_hits_lock = threading.Lock()

CATEGORY_ICONS = (
    (("смартф", "телеф", "phone"), "📱"), (("ноутб", "компьют", "laptop"), "💻"),
    (("наушн", "headph", "аудио"), "🎧"), (("пылес", "vacuum"), "🧹"), (("кофе", "coffee"), "☕"),
    (("книг", "book"), "📚"), (("аксесс", "чехл", "заряд"), "🔌"), (("телевиз", "tv"), "📺"),
    (("час", "watch"), "⌚"), (("планш", "tablet"), "📲"), (("одежд", "обув"), "👕"),
    (("холод", "стирал", "техник"), "🏠"),
)


def _icon(category):
    name = (category or "").lower()
    for stems, icon in CATEGORY_ICONS:
        if any(s in name for s in stems):
            return icon
    return "🛍️"


def _rate_limited():
    key = csrf_token()
    now = time.monotonic()
    with _hits_lock:
        q = _hits[key]
        while q and now - q[0] > RATE_WINDOW:
            q.popleft()
        if len(q) >= current_app.config.get("AI_RATE_LIMIT", RATE_LIMIT):
            return True
        q.append(now)
        if len(_hits) > 5000:
            for k in [k for k, v in _hits.items() if not v]:
                _hits.pop(k, None)
    return False


def _card(item, user):
    can_buy = bool(user) and not user["is_admin"] and item["stock_qty"] > 0
    return {
        "id": item["id"],
        "title": item["title"],
        "price": f"{money(item['price'])} ₸",
        "category": item["category"],
        "seller": item["seller"],
        "rating": item["rating"],
        "reviews": item["reviews"],
        "in_stock": item["stock_qty"] > 0,
        "stock": item["stock_qty"],
        "reason": item.get("reason"),
        "icon": _icon(item["category"]),
        "url": url_for("reviews.show", product_id=item["id"]),
        "add_url": url_for("cart.add_item", product_id=item["id"]) if can_buy else None,
    }


def _cart_count(user):
    try:
        with get_db().cursor() as cur:
            cur.execute(
                """
                SELECT COALESCE(SUM(ci.quantity), 0)
                FROM carts c JOIN cart_items ci ON ci.cart_id = c.cart_id WHERE c.user_id = %s;
                """,
                (user["id"],),
            )
            return int(cur.fetchone()[0])
    finally:
        close_db()


def _error(status, message):
    return jsonify(ok=False, error=message), status


_HTTP_MESSAGES = {
    400: "Сессия устарела. Обновите страницу.",
    403: "Нет доступа.",
    404: "Не найдено.",
    405: "Метод не поддерживается.",
    413: "Слишком длинное сообщение.",
}


def http_error(error):
    if error.code >= 500:
        return server_error(error)
    return _error(error.code, _HTTP_MESSAGES.get(error.code, "Ошибка запроса."))


for _code in _HTTP_MESSAGES:
    bp.register_error_handler(_code, http_error)


@bp.errorhandler(500)
@bp.errorhandler(Exception)
def server_error(error):
    if isinstance(error, HTTPException) and error.code < 500:
        return http_error(error)
    current_app.logger.exception("Ошибка ассистента")
    return _error(500, "Ассистент временно недоступен. Попробуйте ещё раз.")


@bp.route("/chat", methods=["POST"])
def chat():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("message"), str):
        return _error(400, "Пустое сообщение.")
    message = re.sub(r"\s+", " ", payload["message"]).strip()
    if not message:
        return _error(400, "Пустое сообщение.")
    if len(message) > MAX_MESSAGE:
        return _error(400, f"Сообщение слишком длинное (максимум {MAX_MESSAGE} символов).")
    if _rate_limited():
        return _error(429, "Слишком много сообщений. Подождите минуту.")

    user = current_user()
    ctx = session.get("ai_ctx") or {}

    # Порядок: облако -> локальная модель (llama.cpp) -> шаблонные ответы по каталогу.
    for client, name in ((cloud, "cloud"), (local, "local")):
        if not client.enabled:
            continue
        try:
            result = agent.run(message, user, csrf_token(), client=client)
        except CloudError as error:
            current_app.logger.warning("ИИ «%s» недоступен (%s) — пробуем следующий вариант", name, error)
            continue
        lang = result["lang"]
        return jsonify(
            ok=True, reply=result["text"], lang=lang, intent=name,
            products=[_card(item, user) for item in result["products"]],
            suggestions=assistant.T[lang]["sug"]["default"], ai=True,
            understood_by=name, reply_by=name, cart_count=_cart_count(user) if result["cart_changed"] else None,
        )

    rules = nlu.parse(message)
    parsed = rules
    context_followup = bool(ctx) and (rules.followup or (rules.intent == "compare" and rules.ordinals))

    def run_queries(p):
        try:
            with get_db().cursor() as cur:
                res = assistant.answer(cur, message, user=user, ctx=ctx, parsed=p)
                res_cards = [_card(item, user) for item in res.products]
            get_db().rollback()
        finally:
            close_db()
        return res, res_cards

    result, cards = run_queries(parsed)
    if not cards and parsed is not rules and rules.all_intents:
        fallback, fallback_cards = run_queries(rules)
        if fallback_cards:
            parsed, result, cards = rules, fallback, fallback_cards

    text, used_llm = assistant.polish(result, message, ("ru", "en"))

    session["ai_ctx"] = result.ctx
    return jsonify(
        ok=True,
        reply=text,
        lang=result.lang,
        intent=result.intent,
        products=cards,
        suggestions=result.suggestions,
        ai=used_llm or parsed.source == "llm",
        understood_by=parsed.source,
        reply_by="llm" if used_llm else "template",
    )


@bp.route("/status")
def status():
    local_status = local.status()
    return jsonify(ok=True, **cloud.status(), local=local_status["cloud"],
                   local_model=local_status["model"], local_error=local_status["last_error"])


@bp.route("/reset", methods=["POST"])
def reset():
    session.pop("ai_ctx", None)
    agent.clear_history(csrf_token())
    return jsonify(ok=True)
