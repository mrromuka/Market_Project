import re

from flask import Blueprint, flash, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from ..auth import current_user, log_in, log_out, login_required, safe_next_url
from ..constants import ROLE_BUYER, ROLE_SELLER
from ..db import get_db, next_id
from ..services import remove_avatar_file, save_avatar

bp = Blueprint("account", __name__)

MIN_PASSWORD_LENGTH = 6
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def home_for(user):
    if user["is_admin"]:
        return url_for("admin.dashboard")
    if user["is_seller"]:
        return url_for("seller.dashboard")
    return url_for("catalog.home")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user():
        return redirect(home_for(current_user()))

    if request.method == "GET":
        return render_template("register.html", form={"role": request.args.get("role", ROLE_BUYER)})

    form = {
        "full_name": request.form.get("full_name", "").strip(),
        "email": request.form.get("email", "").strip().lower(),
        "phone": request.form.get("phone", "").strip(),
        "role": request.form.get("role", ROLE_BUYER),
        "company_name": request.form.get("company_name", "").strip(),
    }
    password = request.form.get("password", "")
    password2 = request.form.get("password2", "")

    errors = []
    if form["role"] not in (ROLE_BUYER, ROLE_SELLER):
        form["role"] = ROLE_BUYER
    if not form["full_name"]:
        errors.append("Укажите ФИО.")
    if not EMAIL_RE.match(form["email"]):
        errors.append("Укажите корректный email.")
    if len(password) < MIN_PASSWORD_LENGTH:
        errors.append(f"Пароль должен быть не короче {MIN_PASSWORD_LENGTH} символов.")
    if password != password2:
        errors.append("Пароли не совпадают.")
    if form["role"] == ROLE_SELLER and not form["company_name"]:
        errors.append("Укажите название магазина или компании.")

    conn = get_db()
    with conn.cursor() as cur:
        if not errors:
            cur.execute("SELECT 1 FROM users WHERE lower(email) = %s;", (form["email"],))
            if cur.fetchone():
                errors.append("Пользователь с таким email уже зарегистрирован. Попробуйте войти.")

        if errors:
            for message in errors:
                flash(message, "error")
            return render_template("register.html", form=form), 400

        user_id = next_id(cur, "users", "user_id")
        cur.execute(
            """
            INSERT INTO users (user_id, full_name, email, phone, password_hash, role)
            VALUES (%s, %s, %s, %s, %s, %s);
            """,
            (user_id, form["full_name"], form["email"], form["phone"],
             generate_password_hash(password), form["role"]),
        )
        if form["role"] == ROLE_SELLER:
            cur.execute(
                """
                INSERT INTO sellers (seller_id, company_name, contact_email, user_id)
                VALUES (%s, %s, %s, %s);
                """,
                (next_id(cur, "sellers", "seller_id"), form["company_name"], form["email"], user_id),
            )
    conn.commit()

    log_in(user_id)
    flash("Добро пожаловать! Аккаунт создан.", "success")
    return redirect(home_for(current_user()))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(home_for(current_user()))

    next_url = safe_next_url(request.values.get("next"))
    if request.method == "GET":
        return render_template("login.html", next_url=next_url, email="")

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    with get_db().cursor() as cur:
        cur.execute(
            "SELECT user_id, password_hash, is_active FROM users WHERE lower(email) = %s;",
            (email,),
        )
        row = cur.fetchone()

    error = None
    if row is None or not row[1] or not check_password_hash(row[1], password):
        error = "Неверный email или пароль."
        if row is not None and not row[1]:
            error = "Для этого аккаунта пароль не задан. Обратитесь к администратору."
    elif not row[2]:
        error = "Аккаунт заблокирован."

    if error:
        flash(error, "error")
        return render_template("login.html", next_url=next_url, email=email), 401

    log_in(row[0])
    return redirect(next_url or home_for(current_user()))


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    log_out()
    flash("Вы вышли из аккаунта.", "info")
    return redirect(url_for("catalog.home"))


PHONE_RE = re.compile(r"^[0-9+()\-\s]{5,50}$")


@bp.route("/profile")
@login_required
def profile():
    user = current_user()
    stats = {}
    with get_db().cursor() as cur:
        if user["is_seller"]:
            cur.execute("SELECT COUNT(*) FROM products WHERE seller_id = %s;", (user["seller_id"],))
            stats["products"] = cur.fetchone()[0]
        elif not user["is_admin"]:
            cur.execute("SELECT COUNT(*) FROM orders WHERE user_id = %s;", (user["id"],))
            stats["orders"] = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM reviews WHERE user_id = %s;", (user["id"],))
            stats["reviews"] = cur.fetchone()[0]
        else:
            cur.execute("SELECT COUNT(*) FROM users;")
            stats["users"] = cur.fetchone()[0]
    return render_template("profile.html", stats=stats)


@bp.route("/profile/update", methods=["POST"])
@login_required
def profile_update():
    user = current_user()
    full_name = request.form.get("full_name", "").strip()
    phone = request.form.get("phone", "").strip()
    company = request.form.get("company_name", "").strip()

    errors = []
    if not full_name or len(full_name) > 255:
        errors.append("Укажите ФИО (до 255 символов).")
    if phone and not PHONE_RE.match(phone):
        errors.append("Телефон: только цифры, пробелы, +, - и скобки.")
    if user["is_seller"] and (not company or len(company) > 255):
        errors.append("Укажите название магазина (до 255 символов).")
    if errors:
        for message in errors:
            flash(message, "error")
        return redirect(url_for("account.profile"))

    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("UPDATE users SET full_name = %s, phone = %s WHERE user_id = %s;",
                    (full_name, phone or None, user["id"]))
        if user["is_seller"]:
            cur.execute("UPDATE sellers SET company_name = %s WHERE user_id = %s;", (company, user["id"]))
    conn.commit()
    flash("Профиль сохранён.", "success")
    return redirect(url_for("account.profile"))


@bp.route("/profile/password", methods=["POST"])
@login_required
def profile_password():
    user = current_user()
    old = request.form.get("old_password", "")
    new = request.form.get("new_password", "")
    new2 = request.form.get("new_password2", "")

    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("SELECT password_hash FROM users WHERE user_id = %s;", (user["id"],))
        row = cur.fetchone()
        if not row or not row[0] or not check_password_hash(row[0], old):
            flash("Текущий пароль указан неверно.", "error")
        elif len(new) < MIN_PASSWORD_LENGTH:
            flash(f"Новый пароль должен быть не короче {MIN_PASSWORD_LENGTH} символов.", "error")
        elif new != new2:
            flash("Новые пароли не совпадают.", "error")
        else:
            cur.execute("UPDATE users SET password_hash = %s WHERE user_id = %s;",
                        (generate_password_hash(new), user["id"]))
            conn.commit()
            flash("Пароль изменён.", "success")
    return redirect(url_for("account.profile"))


@bp.route("/profile/avatar", methods=["POST"])
@login_required
def profile_avatar():
    user = current_user()
    path, errors = save_avatar(request.files.get("avatar"), user["id"], user["avatar_url"])
    if errors:
        for message in errors:
            flash(message, "error")
        return redirect(url_for("account.profile"))
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("UPDATE users SET avatar_url = %s WHERE user_id = %s;", (path, user["id"]))
    conn.commit()
    flash("Фото профиля обновлено.", "success")
    return redirect(url_for("account.profile"))


@bp.route("/profile/avatar/remove", methods=["POST"])
@login_required
def profile_avatar_remove():
    user = current_user()
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("UPDATE users SET avatar_url = NULL WHERE user_id = %s;", (user["id"],))
    conn.commit()
    remove_avatar_file(user["avatar_url"])
    flash("Фото удалено.", "info")
    return redirect(url_for("account.profile"))
