"""Small Supabase client. Every data call carries the signed-in user's token, so Row Level Security applies."""
import os, time
import requests
from flask import session

env = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(env):
    with open(env, encoding="utf-8") as f: lines = f.readlines()
    for line in lines:
        if "=" in line and not line.startswith("#"):
            k, v = line.strip().split("=", 1); os.environ.setdefault(k, v)

URL = os.environ["SUPABASE_URL"].rstrip("/")
KEY = os.environ["SUPABASE_PUBLISHABLE_KEY"]
http = requests.Session()

class SupaError(Exception):
    def __init__(self, message, status=503):
        super().__init__(message); self.status = status

def call(method, path, token=None, prefer=None, **kw):
    h = {"apikey": KEY}
    if token: h["Authorization"] = f"Bearer {token}"
    if prefer: h["Prefer"] = prefer
    try: r = http.request(method, URL + path, headers=h, timeout=15, **kw)
    except requests.RequestException: raise SupaError("Cannot reach Supabase. Check your internet connection and SUPABASE_URL.")
    try: body = r.json() if r.content else None
    except ValueError: body = None
    if r.ok: return body
    body = body or {}
    code = body.get("code")
    msg = {"23505": "That record already exists.", "23503": "Not saved: this record is used in your history.",
           "23514": "A value is outside the allowed range.", "PGRST202": "Database not set up. Run supabase/migration.sql.",
           "PGRST205": "Database not set up. Run supabase/migration.sql.", "42P01": "Database not set up. Run supabase/migration.sql."}.get(code)
    if code == "P0001": msg = body.get("message")
    raise SupaError(msg or body.get("msg") or body.get("error_description") or body.get("message") or f"Supabase error {r.status_code}.", r.status_code)

def api(method, table, **kw):
    return call(method, f"/rest/v1/{table}", session.get("token"), "return=representation", **kw)

def select(table, **params):
    """Read every row; Supabase returns at most 1000 per request by default."""
    out = []
    while True:
        part = api("GET", table, params=dict(params, limit=1000, offset=len(out)))
        out += part
        if len(part) < 1000: return out

def rpc(name, **args): return api("POST", f"rpc/{name}", json=args)

def sign_in(grant, **data):
    d = call("POST", f"/auth/v1/token?grant_type={grant}", json=data)
    csrf = session.get("csrf"); session.clear(); session.permanent = True
    u = d["user"]
    session.update(csrf=csrf, token=d["access_token"], refresh=d["refresh_token"], expires=time.time() + d["expires_in"],
                   uid=u["id"], user=(u.get("user_metadata") or {}).get("name") or u.get("email"))

def sign_up(name, email, password):
    call("POST", "/auth/v1/signup", json={"email": email, "password": password, "data": {"name": name}})

def sign_out():
    try: call("POST", "/auth/v1/logout?scope=local", session.get("token"))
    except SupaError: pass
