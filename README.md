# Kaspi Market

A Kaspi-style online marketplace built on **PostgreSQL** and **Flask**.
Buyers, sellers and administrators work with one consistent database; an AI shopping assistant and a recommendation engine read only from real store data.

> CSCI2204 Database Management Systems · KBTU · Fall 2026

**Team:** Orazbek Mukhamedjan · Rakhymbay Bekarys · Inis Yersaulet

---

## Table of contents

1. [Problem and idea](#problem-and-idea)
2. [Features](#features)
3. [Tech stack](#tech-stack)
4. [Architecture](#architecture)
5. [Database design](#database-design)
6. [Installation and setup](#installation-and-setup)
7. [Configuration](#configuration)
8. [Running the application](#running-the-application)
9. [Request flow example: checkout](#request-flow-example-checkout)
10. [Security](#security)
11. [AI assistant](#ai-assistant)
12. [Testing](#testing)
13. [Known limitations and future work](#known-limitations-and-future-work)
14. [Project structure](#project-structure)

---

## Problem and idea

On a marketplace, many people buy the same products at the same time. The central technical problem is **data consistency**:

- stock must never go below zero, even if two buyers take the last item at once;
- old orders must not change when a seller changes a price;
- every role must see only its own data.

The solution keeps these rules **inside the database** (transactions, row locks, constraints, a trigger), so they hold whatever the website does.

## Features

| Role | What they can do |
|---|---|
| **Guest** | Browse the catalogue, search, filter and sort, read reviews, use the AI assistant, register and log in |
| **Buyer** | Cart, favourites, checkout, order history, cancel a new order, one review per product, personal recommendations, profile |
| **Seller** | Manage own products (create, edit, price, stock, photo, hide/show), dashboard with revenue, units sold and low-stock alerts, orders containing own products |
| **Administrator** | Platform KPIs, change order status, block users and change roles, manage the category tree, moderate reviews, hide products |

Extra features:

- **Recommendations** computed with SQL (bought together, similar products, similar buyers, rating, popularity).
- **AI shopping assistant** that works only through predefined, parameterised tools (it never writes SQL).
- Voice input and spoken answers (optional).

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | Jinja2 templates, CSS, vanilla JavaScript |
| Backend | Python 3, Flask 3.1, Werkzeug |
| Database access | `psycopg2`, raw parameterised SQL (no ORM) |
| DBMS | PostgreSQL 16 |
| AI (optional) | OpenAI-compatible or Gemini API, local llama.cpp server, Whisper, ElevenLabs / Piper |

Why no ORM: it gives full control over joins, row locking and transactions.
Why PostgreSQL: ACID transactions, `SELECT ... FOR UPDATE` row locks, declarative constraints, window functions and PL/pgSQL.

## Architecture

```
Browser (HTML, CSS, JS)
   │  HTTP GET/POST (+ CSRF token)  ·  fetch() JSON for the AI chat
   ▼
Flask backend (10 blueprints)
   middleware: session · CSRF check · login / role decorators
   routes → services · recommendation engine · AI agent
   │  app/db.py: one psycopg2 connection per request, commit / rollback
   ▼
PostgreSQL 16
   12 tables · 2 views · 7 indexes · 1 function · 1 procedure · 1 trigger
```

## Database design

**12 tables** in third normal form:

| Area | Tables |
|---|---|
| Accounts | `users`, `sellers` |
| Catalogue | `categories` (self-referencing tree), `products`, `reviews` |
| Orders | `orders`, `order_items`, `payments`, `order_status_history` |
| Cart and wishlist | `carts`, `cart_items`, `favorites` |

Key design decisions:

- `orders` ↔ `products` is many-to-many, resolved by `order_items`.
- `order_items.unit_price` stores the price **at the time of purchase**, so later price changes do not alter history.
- The order total is **derived** (view `v_order_summary`), never stored twice.
- Products are hidden (`is_active`), not deleted, so historical orders stay valid.
- One seller profile per user and one cart per user are enforced with `UNIQUE` foreign keys.

**Database objects**

| Type | Objects |
|---|---|
| Constraints | primary keys, foreign keys, `UNIQUE`, `NOT NULL`, `CHECK` (role, price > 0, stock ≥ 0, rating 1–5, order status, quantities, amounts) |
| Views | `v_order_summary`, `v_product_stats` |
| Function | `fn_seller_revenue(seller_id, from, to)` |
| Procedure | `sp_cancel_order(order_id)` – cancels in one transaction, returns stock, refunds payments |
| Trigger | `order_status_guard` – a cancelled order cannot be reopened, a delivered order cannot go back; every status change is logged in `order_status_history` |
| Indexes | `idx_orders_user`, `idx_order_items_order`, `idx_order_items_product`, `idx_reviews_product`, `idx_products_seller`, `idx_orders_status`, `idx_favorites_user` |

**Index effect** (`EXPLAIN ANALYZE`, order history of one user, 20 000 orders and 40 075 order items): about **6.9 ms → 1.1 ms** (≈ 6× faster) after adding `idx_orders_user` and `idx_order_items_order`. PostgreSQL does not index foreign keys automatically.

![ER diagram](kaspi_site/er_diagram.png)

**Relationships** (text ER overview):

```
users 1 ── 0..1 sellers            sellers 1 ── * products
users 1 ── 0..1 carts              categories 1 ── * products
carts 1 ── * cart_items            categories 1 ── * categories   (parent_category_id, tree)
products 1 ── * cart_items         products 1 ── * reviews        users 1 ── * reviews
users 1 ── * orders                users * ── * products          (favorites)
orders 1 ── * order_items          products 1 ── * order_items
orders 1 ── * payments             orders 1 ── * order_status_history
```

**Test data** (generated with a fixed seed, reproducible): 300 users, 60 sellers, 23 categories, 500 products, 20 000 orders, 40 075 order items, 17 387 payments, 3 000 reviews, 120 carts, 229 cart items, 400 favourites.

## Installation and setup

### Requirements

- Python 3.10+
- PostgreSQL 16 (`psql` available in your terminal)
- Git

### 1. Clone and install dependencies

```bash
git clone https://github.com/mrromuka/Market_Project.git
cd Market_Project/kaspi_site      # the application lives in the kaspi_site folder

python -m venv .venv
# Windows (PowerShell):  .venv\Scripts\Activate.ps1
# Linux / macOS:         source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Create the database

```bash
createdb -U postgres kaspi_market
```

### 3. Load schema, migrations and test data

Run the scripts from the `db/` folder in this order:

```bash
psql -U postgres -d kaspi_market -f db/schema.sql
psql -U postgres -d kaspi_market -f db/migration_001.sql
psql -U postgres -d kaspi_market -f db/migration_002.sql
psql -U postgres -d kaspi_market -f db/migration_003.sql
psql -U postgres -d kaspi_market -f db/migration_004.sql
psql -U postgres -d kaspi_market -f db/migration_005.sql
psql -U postgres -d kaspi_market -f db/seed_data.sql
```

Migrations are written with `IF NOT EXISTS`, so they can be re-run safely.

### 4. Configure the environment

```bash
cp .env.example .env        # Windows: Copy-Item .env.example .env
```

Then edit `.env` (see [Configuration](#configuration)). **Never commit `.env`.**

## Configuration

All secrets live in `.env`, which is excluded from Git. Example variables:

| Variable | Meaning |
|---|---|
| `DB_HOST`, `DB_PORT`, `DB_NAME` | PostgreSQL connection (default `localhost`, `5432`, `kaspi_market`) |
| `DB_USER`, `DB_PASSWORD` | database user and password |
| `SECRET_KEY` | Flask session secret (use a long random string) |
| `OPENAI_API_KEY` / `GEMINI_API_KEY` | optional, cloud language model for the AI assistant |
| `ELEVENLABS_API_KEY` | optional, text-to-speech |

The AI keys are optional: without them the assistant falls back to a local model, and then to a rule-based engine that needs no external service.

## Running the application

```bash
python run.py
```

Open **http://127.0.0.1:5000** in your browser (`127.0.0.1` is the local computer, `5000` is the port of the Flask server; `http://localhost:5000` works too).

Optional local language model (used when the cloud API is unavailable):

```bash
start_local_llm.bat        # Windows
```

### Demo accounts

| Role | Email | Password |
|---|---|---|
| Buyer | `<buyer email>` | `<password>` |
| Seller | `<seller email>` | `<password>` |
| Administrator | `<admin email>` | `<password>` |

## Request flow example: checkout

```
Buyer clicks "Checkout"
  → POST /checkout (with CSRF token)
  → backend verifies the session and role
  → SELECT ... FROM cart_items JOIN products ... FOR UPDATE OF p     (lock rows, check stock)
  → INSERT INTO orders, INSERT INTO order_items (unit_price copied)
  → UPDATE products SET stock_qty = stock_qty - quantity
  → DELETE FROM cart_items
  → COMMIT   (any error → ROLLBACK: all or nothing)
  → redirect to /orders, which reads the new order back from the database
```

Two buyers cannot take the last unit: the second one waits for the row lock and then sees the new stock. `CHECK (stock_qty >= 0)` is a second safety net.

## Security

- **SQL injection:** only `%s` placeholders; dynamic identifiers use `psycopg2.sql.Identifier`.
- **Passwords:** salted hashes (`werkzeug.security`).
- **Sessions and forms:** `HttpOnly`, `SameSite=Lax` cookie; CSRF token checked on every POST.
- **Authorization:** `login_required`, `seller_required`, `admin_required`, plus owner-scoped queries (`WHERE seller_id = %s`, `WHERE user_id = %s`).
- **Validation:** in Python for friendly messages, and again by the database (`NOT NULL`, `UNIQUE`, `FOREIGN KEY`, `CHECK`) as the final guarantee.
- **Failures:** a failed query rolls back its transaction and shows an error page with the proper HTTP status; if the database is unreachable at start-up the application logs a warning instead of crashing.
- **Secrets:** kept in `.env`, excluded from Git.

## AI assistant

The assistant answers from real store data only, in Russian, English or Kazakh. It works in three levels: cloud language model with tools → local model → rule-based engine.

How its access is limited:

- The model sees only **descriptions of 10 tools** (`search_products`, `get_product_details`, `compare_products`, `recommend_products`, `list_categories`, `list_sellers`, `store_overview`, `get_my_cart`, `get_my_orders`, `add_to_cart`). It **never writes SQL**.
- Tool names are checked against a whitelist; each tool is a parameterised SQL query written by us.
- `user_id` comes from the login session, **not** from the model, so cart and order tools cannot read other users' data.
- Only `add_to_cart` changes data, and only for a signed-in buyer on an explicit request.
- All arguments from the model are validated; each tool runs in its own transaction (rollback on error).
- At most 6 tool-calling steps per answer; message length ≤ 500 characters; 20 messages per minute per session.
- Product cards are re-read from the database, so the model cannot show an invented price or stock.

## Testing

Constraint checks, for example:

```sql
INSERT INTO reviews (...) VALUES (..., 6, ...);   -- violates chk_reviews_rating
UPDATE products SET stock_qty = -1 WHERE product_id = 1;   -- violates chk_products_stock
```

Trigger and procedure checks:

```sql
CALL sp_cancel_order(16);        -- stock returned, payments refunded, history row written
CALL sp_cancel_order(1);         -- ERROR: delivered order cannot be cancelled
UPDATE orders SET status = 'new' WHERE order_id = 3;   -- ERROR: a cancelled order cannot be reopened
```

End-to-end manual scenario: register a buyer → add a product to the cart → check out → cancel the order (stock is restored, the trigger writes a history row) → open the seller and administrator dashboards → ask the AI assistant a question.

## Known limitations and future work

- Identifiers are generated in Python as `MAX(id) + 1`; `GENERATED ALWAYS AS IDENTITY` should be used to avoid collisions under simultaneous inserts.
- Checkout does not yet create a row in `payments`.
- "One review per product" is enforced in the application; a `UNIQUE (user_id, product_id)` constraint should be added to `reviews`.
- A connection pool would reduce the cost of opening a connection per request.
- Future work: payments at checkout, delivery tracking, partitioning `orders` by year, materialised views for dashboards, a dedicated read-only database role for the AI tools.

## Project structure

```
Market_Project/
├── README.md
└── kaspi_site/
    ├── run.py                  # application entry point
    ├── requirements.txt
    ├── .env.example            # configuration template (no secrets)
    ├── .gitignore
    ├── er_diagram.png          # ER diagram
    ├── start_local_llm.bat     # optional local language model
    ├── ai/                     # intents (rule-based engine), cloud client
    ├── app/                    # Flask application
    │   ├── db.py               # connection per request, commit / rollback
    │   ├── routes/             # blueprints: catalog, account, cart, orders, reviews, favorites, seller, admin, ai, voice
    │   ├── recommendations.py  # recommendation engine (SQL signals)
    │   ├── assistant.py        # rule-based assistant and search
    │   └── ...                 # templates, static files, services
    └── db/                     # schema.sql, migration_001–005, seed_data.sql
```

## License

Educational project for the course CSCI2204 at KBTU.