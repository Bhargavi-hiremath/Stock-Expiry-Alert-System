import csv, io, math, os, secrets, time
from datetime import date, datetime, timedelta
from functools import wraps
from zoneinfo import ZoneInfo
from flask import Flask, Response, abort, flash, g, redirect, render_template_string, request, session, url_for
import supa
from supa import SupaError, select, api, rpc

app = Flask(__name__)


# These templates are kept inside app.py so the app does not depend on a
# separate templates/ folder when deployed to Vercel.
PAGE_TEMPLATE = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{{ title }} | ShelfWatch</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; font-family: Arial, sans-serif; background: #f5f6fa; color: #222; }
    header { background: #263b32; color: white; padding: 17px 5%; }
    header a { color: white; text-decoration: none; margin-right: 16px; }
    main { max-width: 1100px; margin: 28px auto; padding: 0 18px; }
    h1 { margin-top: 0; }
    .panel { background: white; border-radius: 10px; padding: 20px; margin: 18px 0; box-shadow: 0 2px 10px #0000000d; }
    .flash { padding: 12px; border-radius: 6px; margin: 10px 0; background: #e8f4ea; }
    .danger { background: #fdeaea; } .warning { background: #fff4d8; }
    label { display: block; margin: 12px 0 5px; font-weight: bold; }
    input, select { width: 100%; max-width: 520px; padding: 10px; border: 1px solid #bbb; border-radius: 5px; }
    button, .btn { display: inline-block; border: 0; border-radius: 5px; padding: 10px 15px; margin: 12px 6px 4px 0; background: #28734c; color: white; text-decoration: none; cursor: pointer; }
    .danger-btn { background: #b73535; }
    table { width: 100%; border-collapse: collapse; min-width: 600px; }
    th, td { padding: 10px; border-bottom: 1px solid #e4e4e4; text-align: left; }
    th { background: #edf2ee; }
    .table-wrap { overflow-x: auto; }
    .filters { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; }
    .filters label { margin-top: 0; }
    .filters input { width: auto; }
    .muted { color: #666; }
  </style>
</head>
<body>
<header>
  <strong>ShelfWatch</strong>
  {% if session.get('token') %}
    <nav style="margin-top:12px">
      <a href="{{ url_for('dashboard') }}">Dashboard</a>
      <a href="{{ url_for('product_list') }}">Products</a>
      <a href="{{ url_for('suppliers') }}">Suppliers</a>
      <a href="{{ url_for('purchases') }}">Purchases</a>
      <a href="{{ url_for('sales') }}">Sales</a>
      <a href="{{ url_for('report', name='stock') }}">Stock report</a>
      <form method="post" action="{{ url_for('logout') }}" style="display:inline">
        <input type="hidden" name="csrf" value="{{ session.get('csrf', '') }}">
        <button type="submit">Logout</button>
      </form>
    </nav>
  {% endif %}
</header>
<main>
  <h1>{{ title }}</h1>
  {% with messages = get_flashed_messages(with_categories=true) %}
    {% for category, message in messages %}
      <div class="flash {{ category }}">{{ message }}</div>
    {% endfor %}
  {% endwith %}

  {% if fields %}
  <section class="panel">
    <h2>{{ button or 'Save' }}</h2>
    <form method="post" action="{{ request.path }}">
      <input type="hidden" name="csrf" value="{{ session.get('csrf', '') }}">
      {% for field in fields %}
        {% if field.type == 'hidden' %}
          <input type="hidden" name="{{ field.name }}" value="{{ field.value }}">
        {% else %}
          <label for="{{ field.name }}">{{ field.label }}</label>
          {% if field.type == 'select' %}
            <select id="{{ field.name }}" name="{{ field.name }}" {% if field.required %}required{% endif %}>
              {% for option_value, option_label in (field.options or []) %}
                <option value="{{ option_value }}">{{ option_label }}</option>
              {% endfor %}
            </select>
          {% else %}
            <input id="{{ field.name }}" name="{{ field.name }}" type="{{ field.type }}"
                   value="{{ field.value }}" {% if field.required %}required{% endif %}
                   {% if field.type == 'number' %}step="any" min="0"{% endif %}>
          {% endif %}
        {% endif %}
      {% endfor %}
      <button type="submit">{{ button or 'Save' }}</button>
    </form>
  </section>
  {% endif %}

  {% if search or dated or export %}
  <section class="panel">
    <form method="get" class="filters">
      {% if search %}
        <label>Search<br><input name="q" value="{{ request.args.get('q', '') }}" placeholder="Search records"></label>
      {% endif %}
      {% if dated %}
        <label>From date<br><input type="date" name="from" value="{{ request.args.get('from', '') }}"></label>
        <label>To date<br><input type="date" name="to" value="{{ request.args.get('to', '') }}"></label>
      {% endif %}
      <button type="submit">Filter</button>
      {% if export %}<a class="btn" href="{{ url_for('report', name=export, csv=1) }}">Export CSV</a>{% endif %}
    </form>
  </section>
  {% endif %}

  {% if cols %}
  <section class="panel table-wrap">
    <table>
      <thead><tr>{% for col in cols %}<th>{{ col }}</th>{% endfor %}<th>Actions</th></tr></thead>
      <tbody>
      {% for cells, actions in rows %}
        <tr>
          {% for cell in cells %}<td>{{ cell }}</td>{% endfor %}
          <td>
            {% for label, target, is_post in actions %}
              {% if is_post %}
                <form method="post" action="{{ target }}" style="display:inline" onsubmit="return confirm('Are you sure?')">
                  <input type="hidden" name="csrf" value="{{ session.get('csrf', '') }}">
                  <button class="danger-btn" type="submit">{{ label }}</button>
                </form>
              {% else %}
                <a class="btn" href="{{ target }}">{{ label }}</a>
              {% endif %}
            {% endfor %}
          </td>
        </tr>
      {% else %}
        <tr><td colspan="{{ cols|length + 1 }}" class="muted">No records found.</td></tr>
      {% endfor %}
      </tbody>
    </table>
  </section>
  {% endif %}
</main>
</body>
</html>
"""

DASHBOARD_TEMPLATE = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Dashboard | ShelfWatch</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; font-family: Arial, sans-serif; background: #f5f6fa; color: #222; }
    header { background: #263b32; color: white; padding: 17px 5%; }
    header a { color: white; text-decoration: none; margin-right: 16px; }
    main { max-width: 1100px; margin: 28px auto; padding: 0 18px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit,minmax(180px,1fr)); gap: 14px; }
    .card, .panel { background: white; padding: 18px; border-radius: 10px; box-shadow: 0 2px 10px #0000000d; }
    .value { font-size: 25px; font-weight: bold; margin-top: 8px; color: #28734c; }
    table { width: 100%; border-collapse: collapse; min-width: 500px; }
    th, td { padding: 10px; border-bottom: 1px solid #e4e4e4; text-align: left; }
    th { background: #edf2ee; }
    .table-wrap { overflow-x: auto; }
    button { background: #28734c; color: white; border: 0; padding: 9px 13px; border-radius: 5px; cursor: pointer; }
  </style>
</head>
<body>
<header>
  <strong>ShelfWatch</strong>
  <nav style="margin-top:12px">
    <a href="{{ url_for('dashboard') }}">Dashboard</a>
    <a href="{{ url_for('product_list') }}">Products</a>
    <a href="{{ url_for('suppliers') }}">Suppliers</a>
    <a href="{{ url_for('purchases') }}">Purchases</a>
    <a href="{{ url_for('sales') }}">Sales</a>
    <a href="{{ url_for('report', name='stock') }}">Stock report</a>
    <form method="post" action="{{ url_for('logout') }}" style="display:inline">
      <input type="hidden" name="csrf" value="{{ session.get('csrf', '') }}">
      <button type="submit">Logout</button>
    </form>
  </nav>
</header>
<main>
  <h1>Inventory Dashboard</h1>
  {% with messages = get_flashed_messages(with_categories=true) %}
    {% for category, message in messages %}<p>{{ message }}</p>{% endfor %}
  {% endwith %}
  <section class="grid">
    {% for label, value, key in cards %}
      <div class="card"><div>{{ label }}</div><div class="value">{{ value }}</div></div>
    {% endfor %}
  </section>
  <section class="panel" style="margin-top:20px">
    <h2>Recent stock movements</h2>
    <div class="table-wrap">
      <table>
        <tbody>
        {% for row in recent %}
          <tr>{% for value in row %}<td>{{ value }}</td>{% endfor %}</tr>
        {% else %}
          <tr><td>No recent movements.</td></tr>
        {% endfor %}
        </tbody>
      </table>
    </div>
  </section>
</main>
</body>
</html>
"""


# Vercel's deployment directory is read-only. Never create a secret-key file here.
# Set SECRET_KEY in Vercel > Project Settings > Environment Variables.
# The fallback is only for local development.
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "local-development-only-change-this-secret"),
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("HTTPS") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)

def today(): return datetime.now(ZoneInfo(os.environ.get("APP_TIMEZONE", "Asia/Kolkata"))).date()

def text(name, required=True):
    v = request.form.get(name, "").strip()[:200]
    if required and not v: raise ValueError(f"Enter {name.replace('_', ' ')}.")
    return v

def num(name, whole=False, minimum=0):
    try: v = (int if whole else float)(request.form.get(name, ""))
    except ValueError: raise ValueError(f"{name.replace('_', ' ').title()} must be a {'whole ' if whole else ''}number.")
    if not math.isfinite(v) or not minimum <= v <= 1e9: raise ValueError(f"{name.replace('_', ' ').title()} must be at least {minimum}.")
    return v

def day(name):
    try: return date.fromisoformat(request.form.get(name, "")).isoformat()
    except ValueError: raise ValueError(f"Choose a valid {name.replace('_', ' ')}.")

def all_batches():
    if "batches" not in g:
        g.batches = select("inventory_batches", select="*,products(name)", quantity_remaining="gt.0", order="expiry_date,batch_id")
    return g.batches

# Sellable stock excludes expired batches. A batch is sellable through its expiry date.
def products(search=""):
    if "products" not in g:
        g.products = select("products", select="*,categories(name)", order="name,product_id")
        for p in g.products:
            p["category"] = p["categories"]["name"]
            p["stock"] = sum(b["quantity_remaining"] for b in all_batches() if b["product_id"] == p["product_id"] and b["expiry_date"] >= today().isoformat())
    return [p for p in g.products if search.lower() in f"{p['name']} {p['category']} {p['brand']}".lower()]

def batches():
    out = []
    for r in all_batches():
        d = (date.fromisoformat(r["expiry_date"]) - today()).days
        out.append(dict(r, name=r["products"]["name"], days=d, status="Expired" if d < 0 else "Expiring soon" if d <= 30 else "Safe"))
    return out

@app.before_request
def guard():
    if request.method == "POST":
        if not secrets.compare_digest(request.form.get("csrf", "").encode(), session.get("csrf", "-").encode()): abort(400)
    session.setdefault("csrf", secrets.token_hex(16))
    if request.endpoint in ("login", "register", "static"): return
    if not session.get("token"): return redirect(url_for("login"))
    if time.time() > session.get("expires", 0) - 60:
        try: supa.sign_in("refresh_token", refresh_token=session["refresh"])
        except SupaError as e:
            if e.status in (400, 401, 403):
                session.clear(); flash("Your session ended. Sign in again.", "warning"); return redirect(url_for("login"))
            raise

@app.context_processor
def common():
    if not session.get("token") or g.get("failed"): return {}
    try: return dict(alerts=sum(p["stock"] <= p["minimum_stock"] for p in products()) + sum(b["status"] != "Safe" for b in batches()))
    except SupaError: return {}

@app.errorhandler(SupaError)
def supabase_failed(e):
    g.failed = True
    if e.status == 401: session.clear(); flash("Sign in again.", "warning"); return redirect(url_for("login"))
    flash(str(e), "danger")
    return render_template_string(PAGE_TEMPLATE, title="Could not load this page", cols=[], rows=[], fields=None), 503

@app.after_request
def headers(r):
    r.headers["X-Frame-Options"] = "DENY"; r.headers["X-Content-Type-Options"] = "nosniff"
    return r

def action(done):
    """Run a POST and turn validation or Supabase errors into messages."""
    def wrap(fn):
        @wraps(fn)
        def inner(*a, **k):
            try: fn(*a, **k); flash(done, "success")
            except (ValueError, SupaError) as e: flash(str(e), "danger")
            return redirect(request.path if not k else request.referrer or url_for("dashboard"))
        return inner
    return wrap

def pick(rows, key, value): return next((r for r in rows if str(r[key]) == value), None)

def F(name, label, type="text", value="", options=None, required=True):
    return dict(name=name, label=label, type=type, value=value, options=options, required=required)

def page(title, cols, rows, fields=None, button="Save", **kw):
    return render_template_string(PAGE_TEMPLATE, title=title, cols=cols, rows=rows, fields=fields, button=button, **kw)

@app.route("/register", methods=["GET", "POST"])
def register():
    if os.environ.get("ALLOW_REGISTRATION", "1") != "1":
        flash("Registration is closed.", "warning"); return redirect(url_for("login"))
    if request.method == "POST":
        try:
            name, email, pw = text("name"), text("email").lower(), request.form.get("password", "")
            if "@" not in email or len(pw) < 8: raise ValueError("Use a valid email and a password of 8 or more characters.")
            supa.sign_up(name, email, pw)
            flash("Account created. If a confirmation email arrives, open its link, then sign in.", "success"); return redirect(url_for("login"))
        except (ValueError, SupaError) as e: flash(str(e), "danger")
    return page("Create account", [], [], [F("name", "Your name"), F("email", "Email", "email"), F("password", "Password", "password")], "Create account")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        try:
            supa.sign_in("password", email=request.form.get("email", "").strip().lower(), password=request.form.get("password", ""))
            return redirect(url_for("dashboard"))
        except SupaError as e: flash(str(e), "danger")
    return page("Sign in", [], [], [F("email", "Email", "email"), F("password", "Password", "password")], "Sign in")

@app.post("/logout")
def logout():
    supa.sign_out(); session.clear(); return redirect(url_for("login"))

@app.route("/")
def dashboard():
    ps, bs, now = products(), batches(), today()
    sold = select("sales", order="sale_id")
    bought = select("purchase_history", order="id")
    cards = [("Products", len(ps), "products"), ("Sellable units", sum(p["stock"] for p in ps), "stock"),
      ("Today's sales", f"₹{sum(s['total_amount'] for s in sold if s['sale_date'] == now.isoformat()):.2f}", "sales"),
      ("Total purchases", f"₹{sum(r['total'] for r in bought):.2f}", "purchases"),
      ("Low stock", sum(p["stock"] <= p["minimum_stock"] for p in ps), "low"),
      ("Expiring in 30 days", sum(b["status"] == "Expiring soon" for b in bs), "expiring"),
      ("Expired batches", sum(b["status"] == "Expired" for b in bs), "expired")]
    days = [(now - timedelta(i)).isoformat() for i in range(6, -1, -1)]
    chart = dict(days=[d[5:] for d in days],
      sales=[sum(s["total_amount"] for s in sold if s["sale_date"] == d) for d in days],
      purchases=[sum(r["total"] for r in bought if r["date"] == d) for d in days],
      names=[p["name"] for p in ps[:15]], stock=[p["stock"] for p in ps[:15]])
    recent = api("GET", "movements", params=dict(order="date.desc", limit=8))
    return render_template_string(DASHBOARD_TEMPLATE, cards=cards, chart=chart, recent=[list(r.values()) for r in recent])

@app.route("/products", methods=["GET", "POST"])
def product_list():
    if request.method == "POST": return save_product()
    e = pick(products(), "product_id", request.args.get("edit"))
    v = lambda k, d="": e[k] if e else d
    fields = [F("id", "", "hidden", v("product_id"), required=False), F("name", "Product name", value=v("name")),
      F("category", "Category", value=v("category")), F("brand", "Brand", value=v("brand"), required=False),
      F("unit", "Unit", value=v("unit", "Piece")), F("purchase_price", "Purchase price", "number", v("purchase_price")),
      F("selling_price", "Selling price", "number", v("selling_price")), F("minimum_stock", "Minimum stock", "number", v("minimum_stock", 10))]
    rows = [([f"P{p['product_id']:03}", p["name"], p["category"], p["brand"], p["unit"], f"{p['purchase_price']:.2f}", f"{p['selling_price']:.2f}", p["minimum_stock"], p["stock"]],
      [("Edit", url_for("product_list", edit=p["product_id"]), False), ("Delete", url_for("delete", kind="products", id=p["product_id"]), True)])
      for p in products(request.args.get("q", ""))]
    return page("Edit product" if e else "Products", ["ID", "Name", "Category", "Brand", "Unit", "Buy ₹", "Sell ₹", "Minimum", "Available"], rows, fields, search=True)

def save(table, key, values):
    ident = request.form.get("id", "")
    if not ident: return api("POST", table, json=values)
    if not ident.isdigit() or not api("PATCH", table, params={key: f"eq.{ident}"}, json=values): raise ValueError("Record not found.")

@action("Product saved.")
def save_product():
    cat = text("category")
    vals = dict(name=text("name"), brand=text("brand", False), unit=text("unit"), purchase_price=num("purchase_price"),
                selling_price=num("selling_price"), minimum_stock=num("minimum_stock", True))
    found = next((c for c in select("categories", order="category_id") if c["name"].lower() == cat.lower()), None)
    vals["category_id"] = (found or api("POST", "categories", json={"name": cat})[0])["category_id"]
    save("products", "product_id", vals)

@app.route("/suppliers", methods=["GET", "POST"])
def suppliers():
    if request.method == "POST": return save_supplier()
    all_suppliers = select("suppliers", order="name,supplier_id")
    e = pick(all_suppliers, "supplier_id", request.args.get("edit"))
    fields = [F("id", "", "hidden", e["supplier_id"] if e else "", required=False)] + [
      F(k, l, t, e[k] if e else "", required=k in ("name", "phone")) for k, l, t in
      [("name", "Supplier name", "text"), ("phone", "Phone", "tel"), ("email", "Email", "email"), ("address", "Address", "text")]]
    rows = [([s["name"], s["phone"], s["email"], s["address"]], [
      ("History", url_for("report", name="purchases", q=s["name"]), False), ("Edit", url_for("suppliers", edit=s["supplier_id"]), False),
      ("Delete", url_for("delete", kind="suppliers", id=s["supplier_id"]), True)]) for s in all_suppliers]
    return page("Suppliers", ["Name", "Phone", "Email", "Address"], rows, fields)

@action("Supplier saved.")
def save_supplier():
    save("suppliers", "supplier_id", dict(name=text("name"), phone=text("phone"), email=text("email", False), address=text("address", False)))

@app.post("/delete/<kind>/<int:id>")
@action("Deleted.")
def delete(kind, id):
    if kind not in ("products", "suppliers"): abort(404)
    if not api("DELETE", kind, params={f"{kind[:-1]}_id": f"eq.{id}"}): raise ValueError("Record not found.")

@app.route("/purchases", methods=["GET", "POST"])
def purchases():
    if request.method == "POST": return save_purchase()
    fields = [F("product", "Product", "select", options=[(p["product_id"], p["name"]) for p in products()]),
      F("supplier", "Supplier", "select", options=[(s["supplier_id"], s["name"]) for s in select("suppliers", order="name,supplier_id")]),
      F("quantity", "Quantity", "number"), F("purchase_price", "Price per unit", "number"), F("batch_number", "Batch number"),
      F("purchase_date", "Purchase date", "date", today().isoformat()), F("expiry_date", "Expiry date", "date")]
    return report_page("purchases", "Purchase entry", fields, "Record purchase")

@action("Purchase recorded and stock added.")
def save_purchase():
    rpc("record_purchase", p_product=num("product", True, 1), p_supplier=num("supplier", True, 1), p_qty=num("quantity", True, 1),
        p_price=num("purchase_price"), p_batch=text("batch_number"), p_bought=day("purchase_date"), p_expiry=day("expiry_date"))

@app.route("/sales", methods=["GET", "POST"])
def sales():
    if request.method == "POST": return save_sale()
    opts = [(p["product_id"], f"{p['name']} ({p['stock']} available, ₹{p['selling_price']:.2f})") for p in products()]
    return report_page("sales", "Sales entry", [F("product", "Product", "select", options=opts), F("quantity", "Quantity", "number")], "Record sale")

@action("Sale recorded. Stock taken from the earliest-expiring batches.")
def save_sale():
    rpc("record_sale", p_product=num("product", True, 1), p_qty=num("quantity", True, 1))

@app.post("/discard/<int:id>")
@action("Expired stock written off.")
def discard(id):
    rpc("discard_batch", p_batch=id)

REPORTS = dict(stock="Stock", low="Low stock", expiry="Expiry alerts", expiring="Expiring soon", expired="Expired",
               daily="Daily sales", monthly="Monthly sales", sales="Sales history", purchases="Purchases", movements="Stock movements")

def data(name):
    """Return columns, rows (cells, actions) for a report, filtered by search and date."""
    s, start, end = [request.args.get(k, "") for k in ("q", "from", "to")]
    dated = name in ("daily", "monthly", "sales", "purchases", "movements", "expiry", "expiring", "expired")
    col = 0
    if name in ("stock", "low"):
        cols = ["Product", "Category", "Available", "Minimum", "Status"]
        rows = [[p["name"], p["category"], p["stock"], p["minimum_stock"], "Low stock" if p["stock"] <= p["minimum_stock"] else "Available"] for p in products()]
        if name == "low": rows = [r for r in rows if r[4] == "Low stock"]
    elif name in ("expiry", "expiring", "expired"):
        cols, col = ["Product", "Batch", "Quantity", "Expiry date", "Days left", "Status"], 3
        want = dict(expiring="Expiring soon", expired="Expired").get(name)
        found = [b for b in batches() if not want or b["status"] == want]
        rows = [[b["name"], b["batch_number"], b["quantity_remaining"], b["expiry_date"], b["days"], b["status"]] for b in found]
    elif name == "purchases":
        cols = ["Date", "Supplier", "Product", "Batch", "Quantity", "Price ₹", "Total ₹", "Expiry"]
        rows = [[r[k] for k in "date supplier product batch quantity price total expiry_date".split()] for r in select("purchase_history", order="date.desc,id.desc")]
    elif name == "sales":
        cols = ["Date", "Sale no.", "Product", "Batch", "Quantity", "Price ₹", "Total ₹"]
        rows = [[r[k] for k in "date sale_id product batch quantity price total".split()] for r in select("sales_history", order="sale_id.desc,id")]
    elif name in ("daily", "monthly"):
        cols = ["Period", "Number of sales", "Total ₹"]
        sums = {}
        for r in select("sales", order="sale_date.desc,sale_id"):
            if (not start or r["sale_date"] >= start) and (not end or r["sale_date"] <= end):
                n = sums.setdefault(r["sale_date"][:10 if name == "daily" else 7], [0, 0]); n[0] += 1; n[1] += r["total_amount"]
        rows = [[k, c, round(t, 2)] for k, (c, t) in sums.items()]
        start = end = ""
    elif name == "movements":
        cols = ["Date", "Type", "Product", "Batch", "Change"]
        rows = [[r[k] for k in "date type product batch change".split()] for r in select("movements", order="date.desc,batch,type,change")]
    else: abort(404)
    rows = [r for r in rows if s.lower() in " ".join(map(str, r)).lower()
            and (not dated or (not start or r[col] >= start) and (not end or r[col] <= end))]
    return cols, [(r, []) for r in rows], dated

def report_page(name, title, fields=None, button="Save"):
    cols, rows, dated = data(name)
    if name in ("expiry", "expired"):
        ids = {(b["name"], b["batch_number"], b["quantity_remaining"], b["expiry_date"]): b["batch_id"] for b in batches()}
        rows = [(r, [("Write off", url_for("discard", id=ids[tuple(r[:4])]), True)] if r[5] == "Expired" else []) for r, _ in rows]
    return page(title, cols, rows, fields, button, search=True, dated=dated, export=name)

@app.route("/reports/<name>")
def report(name):
    if request.args.get("csv"):
        cols, rows, _ = data(name)
        out = io.StringIO(); w = csv.writer(out); w.writerow(cols)
        for r, _ in rows: w.writerow([f"'{c}" if isinstance(c, str) and c.startswith(("=", "+", "-", "@")) else c for c in r])
        return Response("\ufeff" + out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename={name}.csv"})
    if name not in REPORTS: abort(404)
    return report_page(name, REPORTS[name])

app.jinja_env.globals["reports"] = REPORTS
if __name__ == "__main__":
    app.run(debug=False, port=int(os.environ.get("PORT", 5000)))
