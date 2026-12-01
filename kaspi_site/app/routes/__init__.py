from . import account, admin, ai, cart, catalog, favorites, orders, reviews, seller, voice


def register_blueprints(app):
    for module in (catalog, account, cart, favorites, orders, reviews, seller, admin, ai, voice):
        app.register_blueprint(module.bp)
