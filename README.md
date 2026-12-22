# ShelfWatch: Stock & Expiry Alert System (Supabase)

## Set up
1. Extract the ZIP and open a terminal in `Stock_Expiry_Alert_System`.
2. In Supabase open **SQL Editor > New query**, paste all of `supabase/migration.sql`, click **Run**. Run it once.
   It is meant for a project without these table names; if one exists, nothing is changed and you get an error.
3. In **Authentication**, check that email sign-up is enabled. If "Confirm email" is on, new users must open the
   emailed link before signing in. Set **URL Configuration > Site URL** to your app address (locally http://127.0.0.1:5000).
4. `python -m venv venv`, then activate it: Windows `venv\Scripts\activate`; macOS/Linux `source venv/bin/activate`
5. `pip install -r requirements.txt`
6. `.env` already holds your project URL and publishable key. Never put a secret or service_role key in it.
   If `.env` is missing, copy `.env.example` to `.env`.
7. Check the connection: `python check_connection.py` (expect two OK lines).
8. `python app.py`, open http://127.0.0.1:5000, create an account and sign in.

To confirm data is saved, add a product and look at **Table Editor > products** in Supabase.

## How it works
- Flask talks to Supabase Auth and the Data API with the signed-in user's token. Row Level Security limits each account to its own records.
- Each account is a separate shop. Accounts do not share stock.
- Purchases, sales (earliest expiry first) and write-offs run as database functions, so each succeeds or fails as a whole.
- The `users` table is a profile table. Passwords are stored by Supabase Auth.
- Set `ALLOW_REGISTRATION=0` to hide this app's sign-up page. To block sign-ups altogether, also turn them off in Supabase.
- "Today" is Asia/Kolkata. To change it, edit `shop_today()` in the database and `APP_TIMEZONE`.

## Deploy
Start with `gunicorn app:app`; set the variables from `.env.example`, plus SECRET_KEY and HTTPS=1.

## Testing
`python test_app.py` needs Linux or macOS with local PostgreSQL and PostgREST (see the top of the file). It does not use your project.

## Limitations
Data in an old `database.db` is not copied over. One product per entry, no editing of saved transactions,
no password reset, roles or bills. Reports and dashboard load all records, which will slow down with a very large history.
