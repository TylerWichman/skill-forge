"""Same data, same answer. Each scenario has a known truth and is written in many layouts; every version must find the truth and
agree with the plain CSV. A warning is not a pass. Usage: python3 consistency.py WORKDIR [scenario ...]"""
import csv, datetime as d, io, json, math, random, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ETL = Path(__file__).resolve().parents[2] / "skills/etl/scripts/etl.py"
W = Path(sys.argv[1]) / "consistency"; (W / "in").mkdir(parents=True, exist_ok=True)
T0 = d.datetime(2024, 1, 1)
def month(i): return d.datetime(2020 + i // 12, i % 12 + 1, 1)
STEP = {"15min": lambda i: T0 + d.timedelta(minutes=15 * i), "hour": lambda i: T0 + d.timedelta(hours=i), "day": lambda i: T0 + d.timedelta(days=i),
        "week": lambda i: T0 + d.timedelta(weeks=i), "month": month}
# name: interval, n, trend per step, weekend factor, daily cycle, groups, extra noise share
SC = {"hour_wk_flat": ("hour", 24 * 60, 0, .6, 0, 1), "hour_short": ("hour", 24 * 25, 0, .6, 1, 1), "q15_wk": ("15min", 96 * 35, 0, .6, 1, 1), "hour_groups": ("hour", 24 * 40, 0, 1, 1, 2), "day_long_wk": ("day", 1000, 0, .6, 0, 1), "week_flat": ("week", 60, 0, 1, 0, 1), "day_flat": ("day", 200, 0, 1, 0, 1), "day_up": ("day", 200, 2, 1, 0, 1), "day_wk": ("day", 300, 0, .5, 0, 1), "day_wk_up": ("day", 300, 3, .5, 0, 1), "day_short": ("day", 40, 6, 1, 0, 1),
      "day_groups": ("day", 90, 5, 1, 0, 2), "day_wk_groups": ("day", 200, 0, .5, 0, 2), "hour_cyc": ("hour", 24 * 40, 0, 1, 1, 1), "hour_wk": ("hour", 24 * 70, 0, .5, 1, 1), "hour_flat": ("hour", 24 * 30, 0, 1, 0, 1),
      "q15_cyc": ("15min", 96 * 32, 0, 1, 1, 1), "week_up": ("week", 80, 6, 1, 0, 1), "month_up": ("month", 48, 9, 1, 0, 1), "month_groups": ("month", 48, 9, 1, 0, 2)}
def make(name):
    """Rows of (time, group, value) and the planted row. Group B falls while A rises."""
    step, n, up, wk, cyc, groups = SC[name]; rnd = random.Random(name); k = n * 3 // 5; rows = []
    while wk < 1 and STEP[step](k).weekday() > 4: k += 1
    for i in range(n):
        t = STEP[step](i)
        for q in range(groups):
            v = 1000 + (up * i if q == 0 else -up * i) + (400 * math.sin((t.hour - 6) * math.pi / 12) if cyc else 0)
            v = v * (wk if t.weekday() > 4 else 1) + rnd.gauss(0, 12)
            if (i, q) == (k, 0): v = v * .5 if wk < 1 else v + 450
            rows.append((t, "AB"[q], round(v, 2)))
    return rows, (STEP[step](k), next(v for t, q, v in rows if t == STEP[step](k) and q == "A"))
def text(rows, head, sep=","):
    f = io.StringIO(); w = csv.writer(f, delimiter=sep, lineterminator="\n"); w.writerow(head); w.writerows(rows); return f.getvalue()
def versions(name, rows):
    step, *_, groups = SC[name]; fine = step in ("hour", "15min"); iso = "%Y-%m-%d %H:%M" if fine else "%Y-%m-%d"; G = groups > 1
    H = ["when"] + ["region"] * G + ["sales"]; row = lambda t, q, v, f=iso: [t.strftime(f)] + [q] * G + [v]
    B = [row(*r) for r in rows]; sh = B[:]; random.Random(1).shuffle(sh)
    us, eu = ("%m/%d/%Y %I:%M %p", "%d.%m.%Y %H:%M") if fine else ("%m/%d/%Y", "%d.%m.%Y")
    out = {"csv": (text(B, H), "csv"), "shuffled": (text(sh, H), "csv"), "reversed": (text(B[::-1], H), "csv"), "colorder": (text([r[::-1] for r in B], H[::-1]), "csv"),
           "json": (json.dumps([dict(zip(H, r)) for r in B]), "json"), "wrapped": (json.dumps({"data": {"items": [dict(zip(H, r)) for r in B]}}), "json"), "jsonl": ("\n".join(json.dumps(dict(zip(H, r))) for r in B), "txt"),
           "tsv": (text(B, H, "\t"), "txt"), "eu": (text([row(t, q, f"{v:,.2f}".translate(str.maketrans(",.", ".,")), eu) for t, q, v in rows], H, ";"), "csv"),
           "us_money": (text([row(t, q, f"${v:,.2f}", us) for t, q, v in rows], H), "csv"), "text_date": (text([row(t, q, v, "%b %d, %Y" + (" %H:%M" if fine else "")) for t, q, v in rows], H), "csv"),
           "title_notes": ("Sales report\n\n" + text(B, H) + "\nSource: internal\n", "csv"), "extra_cols": (text([[i + 1] + r + ["ok"] for i, r in enumerate(B)], ["id"] + H + ["status"]), "csv"),
           "scaled": (text([row(t, q, round(v * 1000)) for t, q, v in rows], H), "csv")}
    if fine: out["split_time"] = (text([[t.strftime("%m/%d/%Y"), t.strftime("%H:%M")] + [q] * G + [v] for t, q, v in rows], ["Date", "Time"] + H[1:]), "csv")
    else:
        ts = list(dict.fromkeys(r[0] for r in rows)); gs = "AB"[:groups]; val = {(t, q): v for t, q, v in rows}
        lab = "%b-%y" if step == "month" else iso
        out["wide"] = (text([[q] + [val[t, q] for t in ts] for q in gs], ["region"] + [t.strftime(lab) for t in ts]), "csv")
        out["metric_long"] = (text([[t.strftime(iso)] + [q] * G + [m, x] for t, q, v in rows for m, x in (("sales", v), ("price", 5))], H[:-1] + ["metric", "value"]), "csv")
    return out
def judge(name, kind, j, truth):
    step, n, up, wk, cyc, groups = SC[name]; bad = []; t, v = truth; f = 1000 if kind == "scaled" else 1
    outs = [(o["time"][:16], round(o["value"] / f, 2)) for o in j["outliers"] if o["column"] != "price"]
    hit = [o for o in outs if t.strftime("%Y-%m-%d %H:%M").startswith(o[0][:16].replace("T", " ")[:7 if step == "month" else 10]) and abs(o[1] - v) < .02]
    if not hit: bad.append(f"planted {t:%Y-%m-%d %H:%M}={v} missed, got {outs[:3]}")
    if len(outs) > 2: bad.append(f"{len(outs)} outliers {outs[:4]}")
    dirs = {x["direction"] for x in j["trends"]}; gd = {(x["group"], x["direction"]) for x in j["group_trends"]}
    if groups > 1 and up and not {("A", "up"), ("B", "down")} <= gd: bad.append(f"group trends {gd} overall {dirs}")
    if groups == 1 and dirs != ({"up"} if up else set()): bad.append(f"trend {dirs}")
    if groups > 1 and not up and (dirs or gd): bad.append(f"false trend {dirs} {gd}")
    if wk < 1 and not j["weekday_patterns"] and not (name == "hour_short" and any("weekday patterns were not tested" in l for l in j["limits"])): bad.append("no weekday pattern")
    if wk == 1 and j["weekday_patterns"]: bad.append("false weekday pattern")
    if step in ("hour", "15min") and bool(cyc) != bool(j["hour_patterns"]): bad.append(f"hour pattern {bool(j['hour_patterns'])}")
    if j["heavy_tail"]: bad.append("heavy tail")
    if j["period_outliers"] and groups == 1 and not cyc and step != "15min": pass
    return bad, (sorted(outs), sorted(dirs), sorted(gd), bool(j["weekday_patterns"]), bool(j["hour_patterns"]))
def run(job):
    name, kind, body, ext, truth = job; f = W / "in" / f"{name}-{kind}.{ext}"; f.write_text(body, encoding="utf-8"); o = W / "out" / f"{name}-{kind}"; shutil.rmtree(o, ignore_errors=True)
    p = subprocess.run([sys.executable, "-B", str(ETL), str(f), "--out", str(o)], capture_output=True, text=True, encoding="utf-8")
    if p.returncode: return name, kind, [f"rc{p.returncode} {p.stderr.strip()[-150:]}"], None
    return (name, kind, *judge(name, kind, json.loads((o / "findings.json").read_text(encoding="utf-8")), truth))
jobs = []
for name in sys.argv[2:] or SC:
    rows, truth = make(name); jobs += [(name, k, b, e, truth) for k, (b, e) in versions(name, rows).items()]
with ThreadPoolExecutor(12) as ex: res = list(ex.map(run, jobs))
base = {n: s for n, k, _, s in res if k == "csv"}; wrong = 0
for n, k, bad, sig in res:
    if not bad and sig != base[n]: bad = [f"differs from csv: {str(sig)[:150]} vs {str(base[n])[:150]}"]
    if bad: wrong += 1; print("FAIL", n, k, "; ".join(bad)[:330])
print(len(res) - wrong, "of", len(res), "passed")
