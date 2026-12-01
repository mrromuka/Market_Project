from decimal import Decimal, InvalidOperation
from math import ceil

from .constants import PER_PAGE, STATUS_CANCELLED, STATUS_LABELS


def money(value):
    if value is None:
        return "0"
    value = Decimal(value)
    if value == value.to_integral_value():
        return f"{int(value):,}".replace(",", " ")
    return f"{value:,.2f}".replace(",", " ").replace(".", ",")


def escape_like(value):
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def like_pattern(value):
    return "%" + escape_like(value) + "%"


def paginate(cur, count_sql, params, page):
    cur.execute(count_sql, params)
    total = cur.fetchone()[0]
    pages = max(1, ceil(total / PER_PAGE))
    page = min(max(page, 1), pages)
    return {
        "page": page,
        "pages": pages,
        "total": total,
        "limit": PER_PAGE,
        "offset": (page - 1) * PER_PAGE,
    }


def category_choices(cur):
    cur.execute(
        """
        SELECT c.category_id,
               CASE WHEN p.name IS NULL THEN c.name ELSE p.name || ' › ' || c.name END AS label
        FROM categories c
        LEFT JOIN categories p ON p.category_id = c.parent_category_id
        ORDER BY label;
        """
    )
    return cur.fetchall()


def set_order_status(cur, order_id, new_status):
    if new_status not in STATUS_LABELS:
        return False, "Неизвестный статус."

    cur.execute("SELECT status FROM orders WHERE order_id = %s FOR UPDATE;", (order_id,))
    row = cur.fetchone()
    if row is None:
        return False, "Заказ не найден."

    old_status = row[0]
    if old_status == new_status:
        return True, None
    if old_status == STATUS_CANCELLED:
        return False, "Отменённый заказ нельзя вернуть в работу — оформите новый."
    if old_status == "delivered" and new_status != STATUS_CANCELLED:
        return False, "Доставленный заказ нельзя вернуть на предыдущий этап."

    cur.execute("UPDATE orders SET status = %s WHERE order_id = %s;", (new_status, order_id))

    if new_status == STATUS_CANCELLED:
        cur.execute(
            """
            UPDATE products p SET stock_qty = p.stock_qty + oi.quantity
            FROM order_items oi
            WHERE oi.order_id = %s AND oi.product_id = p.product_id;
            """,
            (order_id,),
        )

    return True, f"Заказ №{order_id}: статус «{STATUS_LABELS[new_status]}»."


def parse_product_form(form, valid_category_ids):
    errors = []
    title = form.get("title", "").strip()
    if not title:
        errors.append("Введите название товара.")
    elif len(title) > 255:
        errors.append("Название слишком длинное (максимум 255 символов).")

    price = None
    try:
        price = Decimal(form.get("price", "").strip().replace(",", ".").replace(" ", ""))
        if not price.is_finite() or price <= 0 or price >= Decimal("100000000"):
            raise InvalidOperation
        price = price.quantize(Decimal("0.01"))
    except InvalidOperation:
        errors.append("Цена должна быть положительным числом.")

    stock = form.get("stock_qty", type=int)
    if stock is None or not 0 <= stock <= 1_000_000:
        errors.append("Количество на складе — целое число от 0.")

    category_id = form.get("category_id", type=int)
    if category_id not in valid_category_ids:
        errors.append("Выберите категорию.")

    data = {"title": title, "price": price, "stock_qty": stock, "category_id": category_id}
    return data, errors


# ---------- изображения товаров ----------
import os as _os
import uuid as _uuid

from flask import current_app as _current_app, url_for as _url_for

_IMAGE_SIGNATURES = (
    ("jpg", lambda h: h.startswith(b"\xff\xd8\xff")),
    ("png", lambda h: h.startswith(b"\x89PNG\r\n\x1a\n")),
    ("gif", lambda h: h.startswith((b"GIF87a", b"GIF89a"))),
    ("webp", lambda h: h[:4] == b"RIFF" and h[8:12] == b"WEBP"),
)


def image_src(value):
    """Путь из БД -> URL для <img>. Внешние ссылки остаются как есть."""
    if not value:
        return ""
    if value.startswith(("http://", "https://")):
        return value
    return _url_for("static", filename=value)


def resolve_image(form, files, current=None):
    """Возвращает (image_url, errors): загруженный файл > ссылка > удаление > текущее значение."""
    upload = files.get("image_file")
    if upload and upload.filename:
        head = upload.stream.read(16)
        upload.stream.seek(0)
        ext = next((e for e, check in _IMAGE_SIGNATURES if check(head)), None)
        if ext is None:
            return current, ["Файл должен быть изображением: JPG, PNG, WEBP или GIF."]
        folder = _os.path.join(_current_app.static_folder, "uploads", "products")
        _os.makedirs(folder, exist_ok=True)
        name = f"{_uuid.uuid4().hex}.{ext}"
        upload.save(_os.path.join(folder, name))
        return f"uploads/products/{name}", []

    url = form.get("image_url", "").strip()
    if url:
        if len(url) > 500 or not url.lower().startswith(("http://", "https://")):
            return current, ["Ссылка на фото должна начинаться с http:// или https:// (до 500 символов)."]
        return url, []

    if form.get("remove_image"):
        return None, []
    return current, []


def save_avatar(upload, user_id, current=None):
    """Сохраняет аватарку в static/uploads/avatars. Возвращает (путь, ошибки)."""
    if not upload or not upload.filename:
        return current, ["Выберите файл с фото."]
    head = upload.stream.read(16)
    upload.stream.seek(0)
    ext = next((e for e, check in _IMAGE_SIGNATURES if check(head)), None)
    if ext is None or ext == "gif":
        return current, ["Фото профиля должно быть JPG, PNG или WEBP."]
    folder = _os.path.join(_current_app.static_folder, "uploads", "avatars")
    _os.makedirs(folder, exist_ok=True)
    name = f"u{user_id}_{_uuid.uuid4().hex[:12]}.{ext}"
    upload.save(_os.path.join(folder, name))
    remove_avatar_file(current)
    return f"uploads/avatars/{name}", []


def remove_avatar_file(path):
    """Удаляет старый файл аватарки, только если он лежит в нашей папке."""
    if not path or not path.startswith("uploads/avatars/"):
        return
    full = _os.path.join(_current_app.static_folder, path)
    try:
        _os.remove(full)
    except OSError:
        pass
