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
