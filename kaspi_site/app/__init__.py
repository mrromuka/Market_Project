import logging
import os
from pathlib import Path

import psycopg2
from flask import Flask, render_template, session

from ai.cloud import cloud, configure_local, local

from . import auth, cli, db
from .config import Config
from .constants import ORDER_STATUSES, ROLE_LABELS, STATUS_LABELS
from .recommendations import get_recommendations
from .routes import register_blueprints
from .services import image_src, money


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)
    auth.init_app(app)
    cli.init_app(app)
    register_blueprints(app)

    app.jinja_env.filters["money"] = money
    app.jinja_env.filters["image_src"] = image_src
    app.jinja_env.filters["status_label"] = lambda s: STATUS_LABELS.get(s, s)
    app.jinja_env.filters["role_label"] = lambda r: ROLE_LABELS.get(r, r)
    app.jinja_env.filters["dict_merge"] = lambda a, b: {**a, **b}
    app.jinja_env.globals["ORDER_STATUSES"] = ORDER_STATUSES

    if app.config["SECRET_KEY"] == "kaspi_super_secret_key" and not app.debug:
        app.logger.warning("SECRET_KEY не задан — используется ключ по умолчанию. Задайте свой в продакшене.")

    cloud.configure(app.config)
    if not (app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true"):
        from ai import voice as _voice
        _voice.preload_local_stt(app.config)
    configure_local(app.config)
    if cloud.enabled or local.enabled:
        logging.getLogger("ai").setLevel(logging.INFO)
        logging.getLogger("app.agent").setLevel(logging.INFO)

    try:
        _conn = psycopg2.connect(host=app.config["DB_HOST"], port=app.config["DB_PORT"], dbname=app.config["DB_NAME"],
                                 user=app.config["DB_USER"], password=app.config["DB_PASSWORD"], connect_timeout=3)
        with _conn, _conn.cursor() as _cur:
            _cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_url VARCHAR(500);")
            _cur.execute(Path(__file__).resolve().parent.parent.joinpath("db", "migration_004_favorites.sql").read_text(encoding="utf-8"))
        _conn.close()
    except psycopg2.Error:
        app.logger.warning("Не удалось проверить колонку users.avatar_url — примените db/migration_003_profile.sql.")

    @app.context_processor
    def inject_globals():
        try:
            user = auth.current_user()
        except psycopg2.Error:
            return {"user": None, "cart_count": 0, "just_added": None, "added_recs": [], "fav_ids": []}

        cart_count = 0
        just_added = None
        added_recs = []
        fav_ids = []
        if user:
            with db.get_db().cursor() as cur:
                cur.execute(
                    """
                    SELECT COALESCE(SUM(ci.quantity), 0)
                    FROM carts c JOIN cart_items ci ON ci.cart_id = c.cart_id
                    WHERE c.user_id = %s;
                    """,
                    (user["id"],),
                )
                cart_count = cur.fetchone()[0]
                try:
                    cur.execute("SELECT product_id FROM favorites WHERE user_id = %s;", (user["id"],))
                    fav_ids = [r[0] for r in cur.fetchall()]
                except psycopg2.Error:
                    db.get_db().rollback()
                just_added = session.pop("just_added", None)
                if just_added:
                    added_recs = [
                        {**r, "base_id": just_added["id"]}
                        for r in get_recommendations(cur, [just_added["id"]], user_id=user["id"])
                    ]
        return {
            "user": user,
            "cart_count": cart_count,
            "just_added": just_added,
            "added_recs": added_recs,
            "fav_ids": fav_ids,
        }

    error_texts = {
        400: ("Некорректный запрос", None),
        403: ("Нет доступа", "У вас нет прав для просмотра этой страницы."),
        404: ("Страница не найдена", "Возможно, она была удалена или адрес введён неверно."),
        405: ("Действие недоступно", "Эту страницу нельзя открыть напрямую. Вернитесь назад и повторите действие."),
        413: ("Слишком большой запрос", "Сократите данные и попробуйте снова."),
        500: ("Что-то пошло не так", "Мы уже знаем об ошибке. Попробуйте обновить страницу чуть позже."),
    }

    def show_error(error):
        code = getattr(error, "code", 500) or 500
        if code == 500:
            db.rollback_quietly()
        title, text = error_texts.get(code, error_texts[500])
        if text is None:
            text = getattr(error, "description", "") or "Проверьте данные и попробуйте снова."
        return render_template("error.html", code=code, title=title, text=text), code

    for code in error_texts:
        app.register_error_handler(code, show_error)

    return app
