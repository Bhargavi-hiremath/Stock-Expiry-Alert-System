"""Integration test against local PostgreSQL + PostgREST. Only /auth is a stand-in for Supabase Auth.
Needs: PostgreSQL 15+ binaries (PG_BIN) and the postgrest binary (POSTGREST). Never touches your real project."""
import base64, hashlib, hmac, json, os, subprocess, tempfile, threading, time, unittest, uuid
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import requests

SECRET = "local-test-secret-of-at-least-32-characters"
PG = os.environ.get("PG_BIN", "/usr/lib/postgresql/16/bin")
TMP = tempfile.mkdtemp()
USERS = {}
os.environ.update(SUPABASE_URL="http://127.0.0.1:54399", SUPABASE_PUBLISHABLE_KEY="test-key", SECRET_KEY="t")

def psql(sql):
    return subprocess.run([f"{PG}/psql", "-h", TMP, "-p", "54398", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-qtAc", sql], check=True, capture_output=True, text=True).stdout.strip()

def b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

def jwt(sub):
    head = b64(b'{"alg":"HS256","typ":"JWT"}') + "." + b64(json.dumps({"sub": sub, "role": "authenticated", "exp": int(time.time()) + 3600}).encode())
    return head + "." + b64(hmac.new(SECRET.encode(), head.encode(), hashlib.sha256).digest())

class Gateway(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def reply(self, status, body=b"{}"):
        self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def handle_any(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path.startswith("/rest/v1"):
            h = {k: v for k, v in self.headers.items() if k in ("Authorization", "Content-Type", "Prefer")}
            r = requests.request(self.command, "http://127.0.0.1:54397" + self.path[8:], headers=h, data=body)
            return self.reply(r.status_code, r.content)
        d = json.loads(body or b"{}")
        if "/signup" in self.path:
            uid = str(uuid.uuid4()); USERS[d["email"]] = (uid, d["password"], d["data"]["name"])
            psql(f"INSERT INTO auth.users VALUES('{uid}','{d['email']}','{json.dumps(d['data'])}')")
        elif "/token" in self.path:
            u = USERS.get(d.get("email"))
            if not u or u[1] != d.get("password"): return self.reply(400, b'{"msg":"Invalid login credentials"}')
            return self.reply(200, json.dumps({"access_token": jwt(u[0]), "refresh_token": "r", "expires_in": 3600, "user": {"id": u[0], "user_metadata": {"name": u[2]}}}).encode())
        self.reply(200)
    do_GET = do_POST = do_PATCH = do_DELETE = handle_any

def setUpModule():
    subprocess.run([f"{PG}/initdb", "-D", f"{TMP}/data", "-A", "trust"], check=True, capture_output=True)
    subprocess.run([f"{PG}/pg_ctl", "-D", f"{TMP}/data", "-o", f"-p 54398 -k {TMP}", "-l", f"{TMP}/log", "-w", "start"], check=True, capture_output=True)
    psql("""CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE authenticator LOGIN NOINHERIT; GRANT anon, authenticated TO authenticator;
      CREATE SCHEMA auth; CREATE TABLE auth.users(id uuid PRIMARY KEY, email text, raw_user_meta_data jsonb);
      CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT (nullif(current_setting('request.jwt.claims',true),'')::json->>'sub')::uuid $$;
      GRANT USAGE ON SCHEMA auth, public TO anon, authenticated""")
    subprocess.run([f"{PG}/psql", "-h", TMP, "-p", "54398", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-qf", "supabase/migration.sql"], check=True, capture_output=True)
    env = dict(os.environ, PGRST_DB_URI=f"postgres://authenticator@/postgres?host={TMP}&port=54398", PGRST_DB_ANON_ROLE="anon", PGRST_JWT_SECRET=SECRET, PGRST_SERVER_PORT="54397")
    global REST, SERVER
    REST = subprocess.Popen([os.environ.get("POSTGREST", "postgrest")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    SERVER = ThreadingHTTPServer(("127.0.0.1", 54399), Gateway); threading.Thread(target=SERVER.serve_forever, daemon=True).start()
    for _ in range(50):
        try:
            if requests.get("http://127.0.0.1:54397/products").status_code in (401, 403): return
        except requests.ConnectionError: pass
        time.sleep(0.2)
    raise RuntimeError("PostgREST did not start")

def tearDownModule():
    REST.kill(); SERVER.shutdown(); subprocess.run([f"{PG}/pg_ctl", "-D", f"{TMP}/data", "stop"], capture_output=True)

class Flow(unittest.TestCase):
    def post(self, c, url, **data):
        with c.session_transaction() as s: data["csrf"] = s.get("csrf")
        return c.post(url, data=data, follow_redirects=True).get_data(as_text=True)

    def user(self, app, email):
        c = app.test_client(); c.get("/register")
        self.assertIn("Account created", self.post(c, "/register", name="Owner", email=email, password="password123"))
        self.assertIn("Invalid login", self.post(c, "/login", email=email, password="wrong"))
        self.assertIn("Dashboard", self.post(c, "/login", email=email, password="password123"))
        return c

    def test_everything(self):
        import app as A
        self.assertEqual(A.app.test_client().get("/").status_code, 302)
        a = self.user(A.app, "a@b.com")
        self.assertEqual(a.post("/products", data={}).status_code, 400)
        prod = dict(name="Milk", category="Dairy", brand="Amul", unit="Packet", purchase_price="25", selling_price="30", minimum_stock="10")
        self.assertIn("Product saved", self.post(a, "/products", **prod))
        self.assertIn("already exists", self.post(a, "/products", **prod))
        self.assertIn("Enter name", self.post(a, "/products", **{**prod, "name": ""}))
        self.assertIn("Product saved", self.post(a, "/products", id="1", **{**prod, "selling_price": "32"}))
        self.assertIn("Supplier saved", self.post(a, "/suppliers", name="ABC", phone="999"))
        self.assertIn("Supplier saved", self.post(a, "/suppliers", id="1", name="ABC", phone="888"))
        day = lambda n: (A.today() + timedelta(n)).isoformat()
        buy = dict(product="1", supplier="1", quantity="10", purchase_price="25", purchase_date=day(-3))
        for batch, n in (("LATE", 90), ("SOON", 5), ("OLD", -1)):
            self.assertIn("stock added", self.post(a, "/purchases", batch_number=batch, expiry_date=day(n), **buy))
        self.assertIn("Check the purchase", self.post(a, "/purchases", batch_number="X", expiry_date=day(-9), **buy))
        self.assertIn("Available: 20", self.post(a, "/sales", product="1", quantity="21"))
        self.assertIn("Sale recorded", self.post(a, "/sales", product="1", quantity="12"))
        self.assertEqual(psql("SELECT string_agg(batch_number||quantity_remaining, ',' ORDER BY batch_id) FROM inventory_batches"), "LATE8,SOON0,OLD10")
        self.assertEqual(psql("SELECT total_amount FROM sales"), "384.00")
        self.assertIn("₹384.00", a.get("/").get_data(as_text=True))
        self.assertIn("Low stock</span>", a.get("/reports/low").get_data(as_text=True))
        self.assertIn("Expired</span>", a.get("/reports/expired").get_data(as_text=True))
        for url in ["/", "/products?edit=1", "/suppliers?edit=1", "/purchases", "/sales"] + [f"/reports/{n}" for n in A.REPORTS]:
            self.assertEqual(a.get(url).status_code, 200, url)
        for n in A.REPORTS:
            self.assertEqual(a.get(f"/reports/{n}?csv=1").mimetype, "text/csv", n)

        b = self.user(A.app, "c@d.com")   # a second shop must see and change nothing of the first
        for n in A.REPORTS:
            self.assertNotIn("Milk", b.get(f"/reports/{n}").get_data(as_text=True), n)
        self.assertIn("not found", self.post(b, "/delete/products/1"))
        self.assertIn("not found", self.post(b, "/products", id="1", **prod))
        self.assertIn("Choose a product", self.post(b, "/sales", product="1", quantity="1"))
        self.assertIn("your own", self.post(b, "/purchases", batch_number="X", expiry_date=day(9), **buy))
        self.assertIn("your own", self.post(b, "/discard/3"))

        self.assertIn("written off", self.post(a, "/discard/3"))
        self.assertIn("used in your history", self.post(a, "/delete/products/1"))
        self.post(a, "/products", **{**prod, "name": "Temp"})
        temp = psql("SELECT product_id FROM products WHERE name='Temp'")
        self.assertIn("Deleted", self.post(a, f"/delete/products/{temp}"))
        self.post(a, "/logout")
        self.assertEqual(a.get("/products").status_code, 302)

if __name__ == "__main__": unittest.main()
