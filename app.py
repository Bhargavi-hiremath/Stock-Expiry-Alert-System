import csv, io, math, os, secrets, time
from datetime import date, datetime, timedelta
from functools import wraps
from zoneinfo import ZoneInfo
from flask import Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for
import supa
from supa import SupaError, select, api, rpc

app = Flask(__name__)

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
    return render_template("page.html", title="Could not load this page", cols=[], rows=[], fields=None), 503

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
    return render_template("page.html", title=title, cols=cols, rows=rows, fields=fields, button=button, **kw)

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
    return render_template("dashboard.html", cards=cards, chart=chart, recent=[list(r.values()) for r in recent])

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
