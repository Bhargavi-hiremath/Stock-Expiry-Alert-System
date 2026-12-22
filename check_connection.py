"""Checks the Supabase URL, key and migration without signing in."""
import supa

try:
    supa.call("GET", "/auth/v1/settings"); print("OK   Supabase reachable and key accepted")
except supa.SupaError as e: raise SystemExit(f"FAIL {e}")
try:
    supa.call("GET", "/rest/v1/products?limit=1"); print("FAIL anonymous users can read products; check RLS and grants")
except supa.SupaError as e:
    print("OK   tables exist and anonymous access is blocked" if e.status in (401, 403) else f"FAIL {e}")
