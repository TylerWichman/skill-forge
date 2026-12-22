"""Lean grader: builds new messy tables at random, with the right answers known from how they were built, and checks the skill
against them. No tokens; a new seed gives new files. Usage: python3 fuzz.py WORKDIR [count] [first_seed]"""
import csv, datetime as d, io, json, random, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ETL = Path(__file__).resolve().parents[2] / "skills/etl/scripts/etl.py"
W = Path(sys.argv[1]) / "fuzz"; (W / "in").mkdir(parents=True, exist_ok=True)
N, S0 = int(sys.argv[2]) if len(sys.argv) > 2 else 200, int(sys.argv[3]) if len(sys.argv) > 3 else 1
DATES = ["%Y-%m-%d", "%m/%d/%Y", "%d.%m.%Y", "%b %d, %Y", "%d %b %Y", "%Y/%m/%d", "%A, %B %d, %Y", "%d-%b-%y"]
NAMES = ["Prepared Foods", "Page Street", "All Saints", "Total Wellness", "Source One", "Notes & Co", "Sum Dental", "Combined Arms"]
def money(v, style):
    if style == "plain": return f"{v:.2f}"
    if style == "comma": return f"{v:,.2f}"
    if style == "usd": return f"${v:,.2f}"
    return f"{v:,.2f}".translate(str.maketrans(",.", ".,"))   # 1.234,56
def case(seed):
    R = random.Random(seed); n = R.randint(12, 90); dated = R.random() < .6; groups = R.random() < .4
    sep = ";" if R.random() < .2 else ","; style = "eu" if sep == ";" and R.random() < .7 else R.choice(["plain", "comma", "usd"])
    dfmt = R.choice(DATES[:3] if style == "eu" else DATES)
    t0 = d.date(2024, 1, 1) + d.timedelta(R.randint(0, 300)); base = R.uniform(50, 5000); k = R.randrange(n) if n >= 30 else None
    rows, truth = [], 0.0
    for i in range(n):
        v = round(base * (1 + R.gauss(0, .05)), 2)
        if i == k: v = round(base * R.choice([8, 12, .05]), 2)
        name = R.choice(NAMES) if R.random() < .04 else f"Item {i + 1}"
        g = ["East", "West", "North"][i % 3] if groups else None
        rows.append({"date": (t0 + d.timedelta(i)).strftime(dfmt) if dated else None, "name": name, "group": g, "amount": v}); truth += v
    rows.sort(key=lambda r: r["group"] or "") if groups else None
    cols = ["date"] * dated + ["name"] + ["group"] * groups + ["amount"]
    if R.random() < .3: cols.insert(R.randrange(len(cols) + 1), "status")
    R.shuffle(cols) if R.random() < .3 else None
    cell = lambda r, c: "ok" if c == "status" else money(r["amount"], style) if c == "amount" else r[c]
    body = [[cell(r, c) for c in cols] for r in rows]
    blank = [""] * len(cols); lab = cols.index("name"); amt = cols.index("amount")
    def total_row(label, value, where=lab):
        x = blank[:]; x[where] = label; x[amt] = money(value, style); return x
    decor = []
    if groups and R.random() < .5:   # subtotals after each group, labelled in the name or group column
        out = []; how = R.choice(["name", "beside", "blank"]); word = R.choice(["Total", "Subtotal", "Combined"])
        for g in ("East", "North", "West"):
            part = [b for b, r in zip(body, rows) if r["group"] == g]; out += part
            x = total_row(f"{g} {word}" if how == "name" else word if how == "beside" else "", sum(r["amount"] for r in rows if r["group"] == g))
            if how != "name": x[cols.index("group")] = g   # East | Total | 300, or East | | 300 (pivot table)
            out.append(x)
        body = out; decor.append("subtotals")
    top = R.random() < .15
    if R.random() < .5:
        x = total_row(R.choice(["Total", "Grand Total", "All items", "TOTAL"]), truth); body = [x] + body if top else body + [x]; decor.append("top total" if top else "total")
    f = io.StringIO(); w = csv.writer(f, delimiter=sep, lineterminator="\n")
    if R.random() < .3: f.write(R.choice(["Monthly report\n", "Acme Corp\nExport\n\n"])); decor.append("title")
    w.writerow(cols); w.writerows(body)
    if R.random() < .3: f.write(R.choice(["\nSource: internal system\n", "Prepared by Dana" + sep * (len(cols) - 1) + "\n", "\n* figures are preliminary\nPage 1 of 1\n"])); decor.append("notes")
    return f.getvalue(), {"rows": n, "sum": round(truth, 2), "row": k + 1 if k is not None and not groups and not top and "title" not in decor else None, "decor": decor, "dated": dated}
def run(seed):
    text, T = case(seed); f = W / "in" / f"f{seed}.csv"; f.write_text(text, encoding="utf-8"); o = W / "out" / f"f{seed}"; shutil.rmtree(o, ignore_errors=True)
    p = subprocess.run([sys.executable, "-B", str(ETL), str(f), "--out", str(o)], capture_output=True, text=True, encoding="utf-8")
    if p.returncode: return seed, [f"rc{p.returncode} {p.stderr.strip()[-120:]}"], T
    j = json.loads((o / "findings.json").read_text(encoding="utf-8")); bad = []
    flagged = any("may be totals or subtotals" in l for l in j["limits"])   # kept and disclosed: Claude removes them (SKILL.md)
    if j["rows_clean"] != T["rows"] and not (flagged and j["rows_clean"] > T["rows"]): bad.append(f"rows {j['rows_clean']} not {T['rows']}")
    s = next((c["stats"].get("sum") for c in j["columns"] if c["name"] == "amount"), None)
    if s is None or (abs(s - T["sum"]) > .05 and not (flagged and j["rows_clean"] > T["rows"])): bad.append(f"sum {s} not {T['sum']}")
    if T["row"] and not any(x["row"] == T["row"] or x.get("clean_row") == T["row"] for x in j["outliers"]): bad.append(f"outlier row {T['row']} missed")
    if T["dated"] and not j["time"]["column"]: bad.append("dates not read")
    if flagged and j["rows_clean"] == T["rows"]: bad.append("false total warning")
    return seed, bad, T
with ThreadPoolExecutor(8) as ex: res = list(ex.map(run, range(S0, S0 + N)))
fails = [(s, b, T) for s, b, T in res if b]
for s, b, T in fails[:25]: print("FAIL seed", s, T["decor"], "; ".join(b)[:200])
print(len(res) - len(fails), "of", len(res), "passed")
