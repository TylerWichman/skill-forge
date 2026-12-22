#!/usr/bin/env python3
"""ETL snapshot: extract a dataset, clean it, analyze it, save clean.csv and findings.json.

Usage: etl.py SOURCE [--header NAME=VALUE]... [--param NAME=VALUE]... [--records DOT.PATH]
                     [--dayfirst] [--decimal comma|dot] [--max-pages N] [--out DIR]
SOURCE is an http(s) URL (GET only) or a local file path. A value of env:VAR is read
from the environment. Exit codes: 0 ok, 1 unexpected internal error, 2 bad usage or unset
variable, 3 extraction failed, 4 no data rows.
"""
import argparse
import csv
import datetime as dt
import io
import json
import math
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation

import numpy as np
import pandas as pd

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass

MAX_BYTES = 500 * 1024 * 1024
UA = "etl-skill/1.0"
SECRETS = []
SENSITIVE_QUERY = re.compile(r"key|token|secret|sig|password|auth", re.I)


class EtlError(Exception):
    def __init__(self, stage, msg, hint="", code=3):
        super().__init__(msg)
        self.stage, self.msg, self.hint, self.code = stage, msg, hint, code


def redact(text):
    text = str(text)
    for s in SECRETS:
        if len(s) >= 3:
            text = text.replace(s, "REDACTED")
    return text


def redact_source(src):
    if not re.match(r"https?://", src, re.I):
        return redact(src)
    p = urllib.parse.urlsplit(src)
    q = [(k, "REDACTED" if SENSITIVE_QUERY.search(k) else v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True)]
    return redact(urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(q), "")))


def clip(text, n=80):
    text = str(text)
    return text if len(text) <= n else text[:n - 1] + "…"


def leaf(name):
    return re.split(r"\.(?=\S)", name)[-1]


def name_tokens(name):
    """Lower-case words of a column name: split at underscores, spaces, hyphens and camelCase."""
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", leaf(str(name)))
    return [t.lower() for t in re.split(r"[^A-Za-z0-9]+", s) if t]


def norm_key(key):
    """Key name for comparisons: ignores case, underscores, hyphens and spaces."""
    return re.sub(r"[\s_\-]", "", str(key)).lower()


def num(x, nd=6):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return None
    return round(float(x), nd)


def join_names(names, limit=8):
    names = [str(n) for n in names]
    shown = ", ".join(f"`{n}`" for n in names[:limit])
    return shown + (f" and {len(names) - limit} more" if len(names) > limit else "")


# ---------------------------------------------------------------- http and decoding
def resolve_pairs(items, what):
    out = {}
    for it in items or []:
        if "=" not in it:
            raise EtlError("usage", f"{what} '{it}' is not NAME=VALUE", "Use NAME=VALUE.", 2)
        k, v = it.split("=", 1)
        if v.startswith("env:"):
            var = v[4:]
            if var not in os.environ:
                raise EtlError("usage", f"environment variable {var} is not set", f"Set {var} and rerun.", 2)
            v = os.environ[var]
            SECRETS.append(v)
        out[k.strip()] = v
    return out


class _Redirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, strip):
        self.strip = strip

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            p = urllib.parse.urlsplit(newurl)
            q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True) if k not in self.strip]
            clean = urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(q), ""))
            return urllib.request.Request(clean, headers={"User-Agent": UA}, method="GET")
        return urllib.request.Request(newurl, headers=dict(req.headers), method="GET")


def http_get(url, headers, strip):
    opener = urllib.request.build_opener(_Redirect(strip))
    for attempt in (0, 1):
        req = urllib.request.Request(url, headers={"User-Agent": UA, **headers}, method="GET")
        try:
            with opener.open(req, timeout=30) as r:
                body = r.read(MAX_BYTES + 1)
                return r.headers, body
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt == 0:
                try:
                    wait = float(e.headers.get("Retry-After", "999"))
                except ValueError:
                    wait = 999
                if wait <= 30:
                    time.sleep(wait)
                    continue
            raise EtlError("extract", f"HTTP {e.code} {e.reason} from {redact_source(url)}",
                           "Check the URL, the credentials and the permissions.")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise EtlError("extract", f"request to {redact_source(url)} failed: {redact(getattr(e, 'reason', e))}",
                           "Check the address and the network, or supply a file.")


def decode(raw):
    if len(raw) > MAX_BYTES:
        raise EtlError("extract", "source is larger than 500 MB", "Supply a subset.")
    for bom, enc in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if raw.startswith(bom):
            return raw.decode(enc), enc
    if b"\x00" in raw[:8192]:
        raise EtlError("extract", "the file looks like a binary format (such as Parquet, SQLite or zip), which is not supported",
                       "Convert it to CSV and rerun.")
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace"), "cp1252"


def looks_html(text, ctype=""):
    head = text.lstrip()[:200].lower()
    return "html" in ctype.lower() or head.startswith("<!doctype") or head.startswith("<html")


# ---------------------------------------------------------------- numbers (R1)
MISSING = {"", "na", "n/a", "n.a.", "null", "none", "nan", "-", "--",
           "#n/a", "#div/0!", "#value!", "#ref!", "#name?", "#num!", "#null!"}
CUR_SYMBOLS = "$€£¥₹"
ISO_CURRENCIES = set("USD EUR GBP JPY CNY RMB INR CAD AUD CHF SEK NOK DKK NZD MXN BRL ZAR RUB KRW SGD HKD PLN TRY AED SAR "
                     "THB IDR MYR PHP CZK HUF ILS CLP COP ARS EGP VND NGN PKR BDT TWD UAH RON KES GHS MAD QAR KWD".split())
SCALE_EXP = {"k": 3, "m": 6, "b": 9, "bn": 9, "mn": 6}
GROUP_SEPS = " \u00a0\u202f\u2009'"
BODY_RE = re.compile(r"(?:[.,]\d|\d)[\d.,\u00a0\u202f\u2009' ]*")
SCI_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)[eE][+-]?\d+")
UNIT_RE = re.compile(r"(?:[A-Za-z°µ][A-Za-z°µ²³]{0,11}(?:/[A-Za-z]{1,8})?|/[A-Za-z]{1,8})")
LEAD_CUR_RE = re.compile(r"(US\$|CA\$|AU\$|NZ\$|HK\$|R\$|C\$|A\$|[$€£¥₹]|[A-Za-z]{3}(?![A-Za-z]))\s*")
PLACEHOLDER_WORDS = {"unknown", "pending", "?", "tbd", "tba", "unk", "missing", "not available", "n/d", "nd"}


def is_currency_token(tok):
    return tok in CUR_SYMBOLS or tok.upper() in ISO_CURRENCIES or tok.upper() in ("US$", "CA$", "AU$", "NZ$", "HK$", "R$", "C$", "A$")


def split_number(u):
    """Split one value into parts: sign, currency, number body, scale letter, unit. None when it is not number-shaped."""
    s = u.strip().replace("\u2212", "-")
    if SCI_RE.fullmatch(s):
        return {"sci": float(s)}
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1].strip()
    m = re.match(r"([+-])\s*", s)
    if m:
        neg, s = neg or m.group(1) == "-", s[m.end():]
    cur = None
    m = LEAD_CUR_RE.match(s)
    if m and is_currency_token(m.group(1)):
        cur, s = m.group(1).upper(), s[m.end():]
        m = re.match(r"([+-])\s*", s)
        if m:
            neg, s = neg or m.group(1) == "-", s[m.end():]
    m = BODY_RE.match(s)
    if not m:
        return None
    body = m.group(0).rstrip()
    rest = s[len(body):].strip()
    if rest == "-" or re.match(r"-\s+[^\d\s]", rest):   # accounting exports: 1,234.56-
        neg, rest = True, rest[1:].strip()
    scale = unit = None
    if rest:
        if is_currency_token(rest) and cur is None:
            cur = rest.upper()
        elif rest.lower() in SCALE_EXP:
            scale = rest.lower()
        elif rest == "%":
            unit = "%"
        elif UNIT_RE.fullmatch(rest):
            unit = rest
        else:
            return None
    return {"neg": neg, "cur": cur, "body": body, "scale": scale, "unit": unit}


def valid_grouping(s, mark):
    m = re.escape(mark)
    if re.fullmatch(rf"\d{{1,3}}(?:{m}\d{{3}})+", s):
        return True
    return mark == "," and re.fullmatch(r"\d{1,2}(?:,\d{2})+,\d{3}", s) is not None


def body_info(b):
    """Evidence about the decimal mark in one number body: (proof, ambiguous_mark) or None when the body is malformed.
    proof is the mark proven to be the decimal mark; ambiguous_mark is a lone mark whose role cannot be told."""
    if not b or not re.fullmatch(r"[\d.,\u00a0\u202f\u2009' ]+", b) or b[-1] in ".,":
        return None
    if any(c in GROUP_SEPS for c in b):
        m = re.fullmatch(r"(\d{1,3}(?:[ \u00a0\u202f\u2009']\d{3})+)(?:([.,])(\d+))?", b)
        return (m.group(2), None) if m else None
    marks = [c for c in b if c in ".,"]
    if not marks:
        return None, None
    if "." in marks and "," in marks:
        last = max(b.rfind("."), b.rfind(","))
        dec, grp = b[last], ("," if b[last] == "." else ".")
        head = b[:last]
        if dec in head or grp not in head or not valid_grouping(head, grp):
            return None
        return dec, None
    mark = marks[0]
    if len(marks) >= 2:
        return (("," if mark == "." else "."), None) if valid_grouping(b, mark) else None
    head, tail = b.split(mark)
    if head == "" or len(tail) != 3 or head.startswith("0") or len(head) > 3:
        return mark, None
    return None, mark


def body_to_text(b, dec):
    s = re.sub(r"[ \u00a0\u202f\u2009']", "", b)
    return s.replace(".", "").replace(",", ".") if dec == "," else s.replace(",", "")


class NumResult:
    def __init__(self):
        self.values, self.unit, self.mixed, self.reason = {}, None, False, None
        self.scaled, self.mark, self.source = False, ".", None
        self.assumption, self.notes, self.dropped, self.needs_context = None, [], [], False


def decide_mark(infos, ctx, res, bodies):
    """Decimal mark for the column (R1 order: --decimal, proof in the column, other columns, ';', dot grouping, default)."""
    proofs = [i[0] for i in infos.values() if i[0]]
    amb = {u: i[1] for u, i in infos.items() if i[1]}
    if ctx.get("decimal"):
        res.source = "arg"
        return ctx["decimal"]
    if proofs:
        res.source = "proof"
        top = max(set(proofs), key=proofs.count)
        if proofs.count(top) / len(proofs) >= 0.9:
            return top
        res.reason = "both '1.234,56' and '1,234.56' style numbers occur, so no single decimal mark fits"
        return None
    if not amb:
        return "."
    others = ctx.get("other_marks")
    if others is None:
        res.needs_context = True
    elif others and len(set(others)) == 1:
        return res_assumed(res, others[0], "other", amb)
    if ctx.get("semicolon"):
        return res_assumed(res, ",", "semicolon", amb)
    bare = [bodies[u] for u in infos if u not in amb and re.fullmatch(r"\d+", bodies[u])]
    dots = [u for u, m in amb.items() if m == "."]
    if not ctx.get("units_differ") and len(dots) >= 3 and len(dots) == len(amb) and bare and len(bare) == len(infos) - len(amb) and all(int(b) < 1000 for b in bare):
        return res_assumed(res, ",", "dotgroup", amb)
    res.source = "default"
    return "."


def res_assumed(res, mark, source, amb):
    res.source = source
    ex = next(iter(amb))
    res.assumption = {"example": ex, "mark": mark}
    return mark


UNIT_FAMILIES = [
    {"mg": 1e-3, "g": 1.0, "gram": 1.0, "grams": 1.0, "kg": 1e3, "kgs": 1e3, "lb": 453.59237, "lbs": 453.59237, "oz": 28.349523125, "ozs": 28.349523125},
    {"mm": 1e-3, "cm": 1e-2, "km": 1e3, "in": 0.0254, "inch": 0.0254, "inches": 0.0254, "ft": 0.3048, "yd": 0.9144, "mi": 1609.344, "miles": 1609.344},
    {"kb": 1e3, "mb": 1e6, "gb": 1e9, "tb": 1e12, "kib": 1024.0, "mib": 1024.0 ** 2, "gib": 1024.0 ** 3, "tib": 1024.0 ** 4},
    {"ms": 1e-3, "s": 1.0, "sec": 1.0, "secs": 1.0, "seconds": 1.0, "min": 60.0, "mins": 60.0, "minutes": 60.0, "h": 3600.0, "hr": 3600.0,
     "hrs": 3600.0, "hours": 3600.0},
    {"ml": 1e-3, "cl": 1e-2, "l": 1.0, "liters": 1.0, "litres": 1.0},
]


def unit_factors(parts, valid, units):
    """Factors that bring every value to the column's most common unit, or None unless all units are of one kind and every value has one."""
    fam = next((f for f in UNIT_FAMILIES if all(u in f for u in units)), None)
    if fam is None or len(parts) != len(valid) or not all(t["unit"] for t in parts.values()):
        return None
    if "mb" in fam and any(re.fullmatch(r"[KMGTkmgt]b", x) and x != x.lower() for x in (t["unit"] for t in parts.values())):
        return None   # Mb may mean megabits
    seen = [t["unit"].lower() for t in parts.values()]
    top = max(sorted(set(seen)), key=seen.count)
    return {**{u: fam[u] / fam[top] for u in units}, "target": units[top]}


def parse_numbers(uniq, ctx=None):
    """Parse the unique strings of one column as numbers. Returns a NumResult; values maps each string to a float or None."""
    ctx = ctx or {}
    res = NumResult()
    toks = {u: split_number(u) for u in uniq}
    valid = {u: t for u, t in toks.items() if t is not None}
    res.values = {u: None for u in uniq}
    curs = {t["cur"] for t in valid.values() if t.get("cur")}
    if len(curs) >= 2:
        res.mixed = True
        return res
    parts = {u: t for u, t in valid.items() if "sci" not in t}
    letters = {t["scale"] for t in parts.values() if t["scale"]}
    scale_is_unit = bool(letters) and len(letters) == 1 and not curs and all(t["scale"] for t in valid.values() if "sci" not in t) \
        and len(parts) == len(valid)
    units = {}
    for t in parts.values():
        label = t["scale"] if (scale_is_unit and t["scale"]) else t["unit"]
        if label:
            units.setdefault(label.lower(), label)
    factor = unit_factors(parts, valid, units) if len(units) >= 2 and not letters and not curs else None
    if factor:
        target = factor.pop("target")
        res.notes.append(f"mixed units were converted to {target} ("
                         + ", ".join(f"1 {units[k]} = {f:.6g} {target}" for k, f in sorted(factor.items()) if f != 1) + ")")
        units = {target.lower(): target}
    elif len(units) >= 2:
        res.reason = "the values carry different units (" + ", ".join(sorted(units.values())) + ")"
        return res
    if letters and units and not scale_is_unit:
        res.reason = ("the values mix scale letters (" + ", ".join(sorted(letters)) + ") with other unit letters ("
                      + ", ".join(sorted(units.values())) + ")")
        return res
    if letters and not scale_is_unit:
        res.scaled = True
        res.notes.append("scale letters (" + ", ".join(sorted(letters)) + ") were multiplied out (K=1000, M=million, B=billion)")
    if scale_is_unit:
        res.notes.append(f"the letter '{next(iter(letters))}' after every value was kept as a unit, not read as a scale (no currency); values are unscaled")
    unit = next(iter(units.values())) if units else None
    if curs:
        unit = next(iter(curs))
    res.unit = unit
    if units and not curs:
        without = [u for u, t in parts.items() if not (t["unit"] or (scale_is_unit and t["scale"]))]
        if without:
            res.notes.append(f"{len(without)} values have no unit and were read in the same unit ({unit})")
    infos, bodies, bad = {}, {}, set()
    for u, t in parts.items():
        info = body_info(t["body"])
        if info is None:
            bad.add(u)
        else:
            infos[u], bodies[u] = info, t["body"]
    mark = decide_mark(infos, {**ctx, "units_differ": bool(factor)}, res, bodies)
    if mark is None:
        return res
    res.mark = mark
    for u, t in valid.items():
        if "sci" in t:
            res.values[u] = t["sci"]
        elif u in infos:
            proof = infos[u][0]
            if ctx.get("decimal") and proof:
                local = proof
            else:
                local = mark
            if proof and proof != local:
                res.dropped.append(u)
                continue
            try:
                d = Decimal(body_to_text(t["body"], local))
                if t["scale"] and not scale_is_unit:
                    d = d.scaleb(SCALE_EXP[t["scale"]])
                v = float(d)
            except (InvalidOperation, ValueError):
                continue
            if factor:
                v = float(f"{v * factor[t['unit'].lower()]:.12g}")
            res.values[u] = -v if t["neg"] else v
    if res.assumption:
        ex = res.assumption["example"]
        read = res.values.get(ex)
        alt = float(body_to_text(parts[ex]["body"], "." if mark == "," else ","))
        res.assumption.update({"read": read, "alt": alt})
    return res


def loose_float(s):
    """One value read without column context (used for totals and header checks). None when it is not a number."""
    if s is None or str(s).strip() == "":
        return None
    return parse_numbers([str(s)]).values.get(str(s))


# ---------------------------------------------------------------- dates (R2)
MON_RE = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
MONTH_NUM = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
MONTH_NAME_RE = re.compile(MON_RE + "$", re.I)
WEEKDAY_PREFIX = r"(?:(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)[a-z]*\.?,?\s+)?"
TIME_SPLIT = re.compile(
    r"^(?P<d>.*?)(?:[T ]\s*(?P<h>\d{1,2}):(?P<mi>\d{2})(?::(?P<s>\d{2})(?:[.,](?P<f>\d+))?)?"
    r"\s*(?P<ap>[AaPp]\.?[Mm]\.?)?\s*(?P<z>Z|UTC|GMT|[+-]\d{2}(?::?\d{2})?)?)?$")
YMD_RE = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")
DMY_RE = re.compile(r"(\d{1,2})([/.\-])(\d{1,2})\2(\d{2}|\d{4})")
YM_RE = re.compile(r"(\d{4})[-/](\d{1,2})")
MONTH_FORMS = [
    re.compile(WEEKDAY_PREFIX + rf"(?P<mon>{MON_RE})\s*(?P<d>\d{{1,2}})(?:st|nd|rd|th)?[\s,]+(?P<y>\d{{4}})", re.I),
    re.compile(WEEKDAY_PREFIX + rf"(?P<d>\d{{1,2}})(?:st|nd|rd|th)?[\s\-/.]*(?P<mon>{MON_RE})[\s\-/.,]*(?P<y>\d{{4}}|\d{{2}})", re.I),
    re.compile(rf"(?P<mon>{MON_RE})[\s\-/.,']*(?P<y>\d{{4}})", re.I),
    re.compile(rf"(?P<y>\d{{4}})[\s\-/.,]*(?P<mon>{MON_RE})", re.I),
    re.compile(rf"(?P<y>\d{{4}})[\s\-/.]+(?P<mon>{MON_RE})[\s\-/.]+(?P<d>\d{{1,2}})", re.I),
]
MON_YY_RE = re.compile(rf"(?P<mon>{MON_RE})[\s\-/.']+(?P<n>\d{{2}})", re.I)
QUARTER_FORMS = [re.compile(r"(?:(?P<fy>FY)\s?)?(?P<y>\d{4})[\s\-_/]?Q(?P<q>[1-4])", re.I),
                 re.compile(r"Q(?P<q>[1-4])[\s\-_/']?(?:(?P<fy>FY)\s?)?(?P<y>\d{4})", re.I)]
WEEK_FORMS = [re.compile(r"(?P<y>\d{4})-?W(?P<w>\d{2})(?:-?(?P<d>[1-7]))?", re.I),
              re.compile(r"W(?P<w>\d{1,2})[\s\-/](?P<y>\d{4})", re.I)]
TIME_NAME_RE = re.compile(r"date|time|created|updated|epoch|unix")
END_WORDS = {"ts", "t", "dt", "at"}
EPOCH_MIN, EPOCH_MAX = 631152000, 4102444800


def mon_number(tok):
    return MONTH_NUM[tok.lower().rstrip(".")[:3]]


def has_time_word(name):
    toks = name_tokens(name)
    return any(TIME_NAME_RE.search(t) for t in toks) or bool(toks and toks[-1] in END_WORDS)


def two_digit_year(n):
    return 2000 + n if n < 70 else 1900 + n


class DateParse:
    def __init__(self, uniq):
        self.values = {u: None for u in uniq}
        self.zones = {u: "unspecified" for u in uniq}
        self.assumptions, self.disclosures, self.unread = [], [], None
        self.fiscal = self.named = False
        self.month_year = None          # 'certain' or 'assumed' when Jan-25 style labels were read as month and year
        self.inferred = None            # name of an inferred numeric form, when one was used


def to_datetime_utc(day, m, zone_text):
    """Combine a day and the matched time part; returns (naive datetime in UTC, zone label)."""
    hour = int(m.group("h")) if m.group("h") else 0
    minute = int(m.group("mi")) if m.group("mi") else 0
    sec = int(m.group("s")) if m.group("s") else 0
    micro = int((m.group("f") + "000000")[:6]) if m.group("f") else 0
    ap = (m.group("ap") or "").lower().replace(".", "")
    if ap:
        if not 1 <= hour <= 12:
            return None, None
        hour = hour % 12 + (12 if ap == "pm" else 0)
    d = dt.datetime(day.year, day.month, day.day, hour, minute, sec, micro)
    if zone_text:
        z = zone_text.upper()
        off = dt.timedelta(0)
        if z[0] in "+-":
            digits = z[1:].replace(":", "")
            off = dt.timedelta(hours=int(digits[:2]), minutes=int(digits[2:4] or 0))
            off = off if z[0] == "+" else -off
        return d - off, "UTC"
    return d, "unspecified"


def parse_day_part(dp, day_first, with_time, res):
    """One date (no time) written in any supported day-level form; a ('monyy', mon, n) marker for 'Jan-25' labels."""
    m = YMD_RE.fullmatch(dp)
    if m:
        y, mo, d = map(int, m.groups())
        return dt.datetime(y, mo, d)
    m = DMY_RE.fullmatch(dp)
    if m and not (m.group(2) == "." and len(m.group(4)) == 2 and not res.named):
        a, b, y = int(m.group(1)), int(m.group(3)), int(m.group(4))
        if len(m.group(4)) == 2:
            y = two_digit_year(y)
        day, mon = (a, b) if day_first else (b, a)
        return dt.datetime(y, mon, day)
    if with_time:
        for pat in MONTH_FORMS[:2] + MONTH_FORMS[4:]:
            m = pat.fullmatch(dp)
            if m:
                return month_form_date(m)
        return None
    m = YM_RE.fullmatch(dp)
    if m:
        return dt.datetime(int(m.group(1)), int(m.group(2)), 1)
    for pat in MONTH_FORMS:
        m = pat.fullmatch(dp)
        if m:
            return month_form_date(m)
    m = MON_YY_RE.fullmatch(dp)
    if m:
        return ("monyy", mon_number(m.group("mon")), int(m.group("n")))
    for pat in QUARTER_FORMS:
        m = pat.fullmatch(dp)
        if m:
            if m.group("fy"):
                res.fiscal = True
            return dt.datetime(int(m.group("y")), 3 * (int(m.group("q")) - 1) + 1, 1)
    for pat in WEEK_FORMS:
        m = pat.fullmatch(dp)
        if m:
            g = m.groupdict()
            day = dt.date.fromisocalendar(int(g["y"]), int(g["w"]), int(g.get("d") or 1))
            return dt.datetime(day.year, day.month, day.day)
    return None


def month_form_date(m):
    g = m.groupdict()
    y = int(g["y"])
    if len(g["y"]) == 2:
        y = two_digit_year(y)
    return dt.datetime(y, mon_number(g["mon"]), int(g.get("d") or 1))


CLOCK = r"\d{1,2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?(?:\s*[AaPp]\.?[Mm]\.?)?"
ZONE_NAMES = {"EST": "-05:00", "EDT": "-04:00", "CST": "-06:00", "CDT": "-05:00", "MST": "-07:00", "MDT": "-06:00", "PST": "-08:00", "PDT": "-07:00"}
TIDY = [(re.compile(a, re.I), b) for a, b in (
    (r"\s+", " "),
    (r"\[[A-Za-z_/+\-]+\]$", ""),                                                             # ...-05:00[America/New_York]
    (r"(?<=\d) ?([-/.]) ?(?=\d)", r"\1"),                                                      # 2024 - 01 - 31
    (r"^['\"](.*)['\"]$", r"\1"),
    (r" ?\((?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\)$", ""),                                      # 2024-01-31 (Wed)
    (r"^(\d{4})_(\d{2})_(\d{2})", r"\1-\2-\3"),
    (r"^(\d{1,2}) (\d{1,2}) (\d{4})(?=$| )", r"\1/\2/\3"),                                     # 31 01 2024
    (r"^(\d{4}-\d{2}-\d{2})-(\d{2})[:.](\d{2})[:.](\d{2})", r"\1 \2:\3:\4"),                 # 2024-01-31-15.00.00
    (r"^(\d{1,2})([a-z]{3})(\d{4}):?(?=$|\d{2}:)", r"\1 \2 \3 "),                              # 31Jan2024:15:00:00
    (r"(?<=[\d ]) (\d{1,2})h(\d{2})$", r" \1:\2"),                                             # 15h30
    (r"(?<=\d{4}) (\d{1,2}) ?([ap]m)$", r" \1:00 \2"),                                         # 01/31/2024 3 PM
    (r"^(\d{1,2}(?:st|nd|rd|th)?) of (?=[a-z])", r"\1 "),                                       # 1st of January 2024
    (r"^(\d{4})(\d{2})(\d{2})[T ](\d{2}):?(\d{2}):?(\d{2})?(?=$|Z|[+-]| )", lambda m: "{}-{}-{} {}:{}:{}".format(*m.groups("00"))),   # 20240131T1500
    (r"^(\d{1,2}/[a-z]{3}/\d{4}):(?=\d{2}:)", r"\1 "),                                        # 31/Jan/2024:15:00:00 (web logs)
    (r"^(?:[a-z]{3,9},? )?([a-z]{3,9}) (\d{1,2}) (" + CLOCK + r")( [a-z]{3,4})? (\d{4})$", lambda m: f"{m[1]} {m[2]}, {m[5]} {m[3]}{m[4] or ''}"),   # Wed Jan 31 15:00:00 2024
    (r"^(" + CLOCK + r"),? (?!Z$|UTC$|GMT$|[+-])(\S.*)$", r"\2 \1"),                             # 15:00 31/01/2024
    (r"(?:,| at|,? -) ?(?=" + CLOCK + r")", " "),                                               # 01/31/2024, 3:00 PM
    (r"^(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)[a-z]*\.?,? (?=\d+[-/.])", ""),          # Wed 01/31/2024
)]


PLAIN_DATE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?|\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}|[^\d]*|\d+(?:\.\d+)?")
TIDIED = {}   # spelling -> tidy form, since a column is read more than once


def tidy_date(u, res=None):
    """One spelling for the many ways a date and time are written; unknown text passes through unchanged."""
    s = u.strip()
    if PLAIN_DATE.fullmatch(s):
        return s
    if s in TIDIED:
        return TIDIED[s]
    raw = s
    for pat, new in TIDY:
        s = pat.sub(new, s, count=0 if pat.pattern in (r"\s+", TIDY[2][0].pattern) else 1).strip()
    m = re.search(r"(?<=[\dMm]) ?([ECMP][SD]T)$", s)
    if m and ":" in s:
        s = s[:m.start()] + ZONE_NAMES[m[1]]
        if res is not None and not any("time zone" in x for x in res.disclosures):
            res.disclosures.append("time zone abbreviations such as `" + m[1] + "` were read as US time zones and converted to UTC")
        return s   # not remembered, so that every column gets the disclosure
    TIDIED[raw] = s
    return s


def day_first_choice(uniq, dayfirst, res):
    """Day/month order for D/M/Y values: a number above 12 decides; otherwise month first unless --dayfirst."""
    d_has = m_has = amb = False
    dots = 0
    for u in uniq:
        m = TIME_SPLIT.match(tidy_date(u))
        mm = DMY_RE.fullmatch(m.group("d")) if m else None
        if mm:
            amb = True
            dots += mm.group(2) == "."
            d_has = d_has or int(mm.group(1)) > 12
            m_has = m_has or int(mm.group(3)) > 12
    if d_has and not m_has:
        return True
    if m_has and not d_has:
        return False
    dayfirst = dayfirst or dots > len(uniq) / 2   # 31.01.2024 is a day-first style
    if amb:
        res.assumptions.append("day/month order could not be determined from the values; assumed " + ("day first" if dayfirst else "month first"))
    return bool(dayfirst)


def parse_one_date(u, day_first, res):
    m = TIME_SPLIT.match(tidy_date(u, res))
    if not m:
        return None
    day = parse_day_part(m.group("d"), day_first, bool(m.group("h")), res)
    if isinstance(day, tuple) or day is None:
        return None if (day is None or m.group("h")) else day
    if m.group("h") is None:
        return day, "unspecified"
    v, z = to_datetime_utc(day, m, m.group("z"))
    return (v, z) if v else None


def resolve_month_year(deferred, res):
    """'Jan-25' labels: month and year, or a day of the month? Decided for the whole column (R2)."""
    months = {mon for mon, _ in deferred.values()}
    nums = {n for _, n in deferred.values()}
    ex = next(iter(deferred))
    certain = any(n == 0 or n > 31 for n in nums)
    run = sorted(nums) == list(range(min(nums), max(nums) + 1))
    if certain or (len(months) > len(nums) and run):
        for u, (mon, n) in deferred.items():
            res.values[u], res.zones[u] = dt.datetime(two_digit_year(n), mon, 1), "unspecified"
        res.month_year = "certain" if certain else "assumed"
        if not certain:
            mon0, n0 = deferred[ex]
            res.disclosures.append(f"month-year labels such as `{ex}` were read as {dt.date(two_digit_year(n0), mon0, 1):%B %Y}, "
                                   f"not as day {n0} of the month")
    else:
        res.unread = (f"values such as `{ex}` have a month and a two-digit number but no year could be established "
                      "(the number could be a day of the month), so they were not read as dates and were not used as a time axis")


def valid_compact(u):
    try:
        if len(u) == 8:
            d = dt.datetime(int(u[:4]), int(u[4:6]), int(u[6:8]))
        elif len(u) == 14:
            d = dt.datetime(int(u[:4]), int(u[4:6]), int(u[6:8]), int(u[8:10]), int(u[10:12]), int(u[12:14]))
        else:
            return None
    except ValueError:
        return None
    return d if 1900 <= d.year <= 2100 else None


def epoch_value(v, units=(1, 1e3, 1e6, 1e9)):
    """Datetime for an epoch number in seconds, ms, µs or ns when it falls from 1990 to 2100."""
    for k in units:
        if EPOCH_MIN * k <= v <= EPOCH_MAX * k:
            return dt.datetime.fromtimestamp(v / k, dt.timezone.utc).replace(tzinfo=None)
    return None


def numeric_dates(res, uniq, name, order):
    """Dates written as plain numbers: YYYYMMDD, YYYYMM, epoch time, Excel serial days. Fills res or leaves it empty."""
    toks = name_tokens(name)
    named = has_time_word(name)
    vals = {u: float(u) for u in uniq}
    if all(re.fullmatch(r"\d{8}|\d{14}", u) for u in uniq):
        found = {u: valid_compact(u) for u in uniq}
        if all(found.values()) and (len(uniq) >= 3 or named):
            res.values.update(found)
            res.inferred = "compact"
        return
    if all(re.fullmatch(r"\d{6}", u) and 190001 <= int(u) <= 210012 and 1 <= int(u[4:]) <= 12 for u in uniq):
        if any(re.search(r"date|month|period", t) for t in toks):
            res.values.update({u: dt.datetime(int(u[:4]), int(u[4:]), 1) for u in uniq})
            res.inferred = "yyyymm"
        elif len(uniq) >= 3:
            res.unread = "6-digit values look like YYYYMM months, but the name does not say date, month or period, so they were kept as numbers"
        return
    if named:
        found = {u: epoch_value(v) for u, v in vals.items()}
        if sum(x is not None for x in found.values()) >= 0.9 * len(uniq):
            res.values.update(found)
            res.zones.update({u: "UTC" for u in uniq})
            res.inferred = "epoch"
            return
    if (named or {"when", "day"} & set(toks)) and all(20000 <= v <= 60000 for v in vals.values()):
        res.values.update({u: dt.datetime(1899, 12, 30) + dt.timedelta(days=v) for u, v in vals.items()})
        res.inferred = "excel_serial"
        return
    if not named and order and len(order) >= 3:
        unnamed_epoch(res, uniq, vals, order)


def unnamed_epoch(res, uniq, vals, order):
    """Epoch seconds or ms without a time-like name: only when strictly ordered whole minutes in 2000..now+10 years."""
    lo = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc).timestamp()
    hi = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=3652)).timestamp()
    seq = [float(x) for x in order]
    for k, step in ((1, 60), (1e3, 60000)):
        if all(lo * k <= v <= hi * k and v % step == 0 for v in seq):
            diffs = np.diff(seq)
            if (diffs > 0).all() or (diffs < 0).all():
                res.values.update({u: dt.datetime.fromtimestamp(v / k, dt.timezone.utc).replace(tzinfo=None) for u, v in vals.items()})
                res.zones.update({u: "UTC" for u in uniq})
                res.inferred = "epoch_unnamed"
                return


def parse_dates(uniq, name="", dayfirst=False, order=None):
    """Read the unique strings of a column as dates. Returns a DateParse (values: string -> datetime or None)."""
    res = DateParse(uniq)
    res.named = bool(name) and has_time_word(name)
    if uniq and all(re.fullmatch(r"\d+(?:\.\d+)?", u) for u in uniq):
        numeric_dates(res, uniq, name, order)
        return res
    day_first = day_first_choice(uniq, dayfirst, res)
    deferred = {}
    for u in uniq:
        try:
            r = parse_one_date(u, day_first, res)
        except (ValueError, OverflowError):
            r = None
        if isinstance(r, tuple) and r and r[0] == "monyy":
            deferred[u] = (r[1], r[2])
        elif r:
            res.values[u], res.zones[u] = r
    if deferred:
        resolve_month_year(deferred, res)
    return res


# ---------------------------------------------------------------- JSON layouts (R4)
ERR_KEYS = ("error", "errors", "message")
META_KEYS = {"total", "total_count", "count", "page", "pages", "per_page", "limit", "offset", "status", "success",
             "ok", "next", "previous", "prev", "has_more", "code", "error", "errors", "message"}
EMPTY_KEYS = ("data", "results", "items", "records", "rows", "features", "entries")
NAME_KEYS = ("columns", "fields", "headers", "header", "cols", "names")
DATA_KEYS = ("data", "rows", "values", "records")


class Layout:
    """What json_rows found: the rows (raw values), where they came from, what else was there."""

    def __init__(self):
        self.rows, self.path, self.name = [], None, ""
        self.others, self.meta, self.notes, self.limits = [], [], [], []
        self.header_info = None
        self.joined = []


def scalar_str(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def is_scalar(v):
    return not isinstance(v, (dict, list))


def is_typed_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def flatten(d, prefix=""):
    """Flatten nested objects with dots; lists and empty objects stay as JSON text. Scalars keep their JSON type."""
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict) and v:
            out.update(flatten(v, key + "."))
        elif isinstance(v, (dict, list)):
            out[key] = scalar_str(v)
        else:
            out[key] = v
    return out


def unique_names(names):
    seen, out = {}, []
    for i, h in enumerate(names):
        h = str(h).strip() or f"col{i + 1}"
        if h in seen:
            seen[h] += 1
            h = f"{h}_{seen[h]}"
        else:
            seen[h] = 1
        out.append(h)
    return out


def rows_to_frame(rows):
    """Raw-valued row dicts -> (all-string DataFrame, set of columns whose every value was a JSON/Excel number)."""
    keys = list(dict.fromkeys(k for r in rows for k in r))
    data, typed = {}, set()
    for k in keys:
        vals = [r.get(k) for r in rows]
        data[k] = [scalar_str(v) for v in vals]
        present = [v for v in vals if v is not None and v != ""]
        if present and all(is_typed_number(v) for v in present):
            typed.add(k)
    return pd.DataFrame(data, dtype=str), typed


def list_of_dicts(v):
    return isinstance(v, list) and bool(v) and all(isinstance(i, dict) for i in v)


def table_list(v):
    """A list of 2 or more equal-width lists of scalars, width 2 or more."""
    if not (isinstance(v, list) and len(v) >= 2 and all(isinstance(r, list) for r in v)):
        return False
    w = len(v[0])
    return w >= 2 and all(len(r) == w and all(is_scalar(c) for c in r) for r in v)


def columnar_keys(d, min_cols=1):
    """Keys of a dict that is a table stored as equal-length lists of scalars, else None.
    error/errors/message are ignored when empty or null, and count as columns when filled in."""
    keys = [k for k, v in d.items() if not (k in ERR_KEYS and (v is None or v == "" or v == [] or v == {}))]
    if len(keys) < min_cols or not keys or all(k in ERR_KEYS for k in keys):
        return None
    if not all(isinstance(d[k], list) for k in keys) or len({len(d[k]) for k in keys}) != 1:
        return None
    if any(isinstance(i, (dict, list)) for k in keys for i in d[k]):
        return None
    return keys


def columns_to_rows(d, keys):
    return [{k: d[k][i] for k in keys} for i in range(len(d[keys[0]]))]


def get_path(obj, path):
    for part in path.split("."):
        if isinstance(obj, dict) and part in obj:
            obj = obj[part]
        else:
            raise EtlError("extract", f"records path '{path}' not found in the JSON", "Check --records.")
    return obj


def no_records(where):
    return EtlError("extract", f"the source returned no records ('{where}' is an empty list)",
                    "Check the query or date range, or supply a different source.", 4)


def candidates(obj):
    """Lists of objects, tables and column dicts within 3 keys of the root: [(path, kind, length)]."""
    out = []

    def go(d, path, level):
        for k, v in d.items():
            p = path + [k]
            name = ".".join(str(x) for x in p)
            if isinstance(v, list):
                if list_of_dicts(v):
                    out.append((name, "objects", len(v)))
                elif table_list(v):
                    out.append((name, "table", len(v)))
            elif isinstance(v, dict):
                keys = columnar_keys(v, 2)
                if keys and len(v[keys[0]]) > 0:
                    out.append((name, "columns", len(v[keys[0]])))
                elif level < 2:
                    go(v, p, level + 1)

    if isinstance(obj, dict):
        go(obj, [], 0)
    return out


def nested_search(obj, path, depth, wrapper, cols, empties):
    """Look within 3 levels for a dict holding columns, or a wrapper around an empty list."""
    if not isinstance(obj, dict) or depth > 3:
        return
    for k, v in obj.items():
        if not isinstance(v, dict):
            continue
        p = f"{path}.{k}" if path else k
        keys = columnar_keys(v, 2)
        if keys and len(v[keys[0]]) > 0:
            cols.append((p, len(v[keys[0]])))
            continue
        w = wrapper and all(kk == k or kk in META_KEYS for kk in obj)
        for kk in EMPTY_KEYS:
            if isinstance(v.get(kk), list) and not v[kk] and w and all(x == kk or x in META_KEYS for x in v):
                empties.append(f"{p}.{kk}")
        nested_search(v, p, depth + 1, w, cols, empties)


def dict_levels(obj, max_level=3, skip=None):
    """Every dict reachable through dict keys within max_level levels: (path tuple, dict). skip is a path prefix to leave out."""
    out = []

    def go(d, path, level):
        out.append((path, d))
        if level >= max_level:
            return
        for k, v in d.items():
            p = path + (k,)
            if isinstance(v, dict) and not (skip is not None and p[:len(skip)] == skip):
                go(v, p, level + 1)

    if isinstance(obj, dict):
        go(obj, (), 0)
    return out


def find_names_data(obj):
    """Layout 3: a list of column names next to a list of equal-width rows. Returns (path, rows) or None."""
    for path, d in dict_levels(obj):
        keymap = {norm_key(k): k for k in d}
        names = next((d[keymap[k]] for k in NAME_KEYS if k in keymap and isinstance(d[keymap[k]], list) and d[keymap[k]]), None)
        data = next(((keymap[k], d[keymap[k]]) for k in DATA_KEYS if k in keymap and isinstance(d[keymap[k]], list)), None)
        if names is None or data is None:
            continue
        labels = []
        for n in names:
            if isinstance(n, dict):
                n = n.get("name", n.get("id"))
            if not isinstance(n, str) or not n.strip():
                labels = None
                break
            labels.append(n)
        rows = data[1]
        if labels and rows and all(isinstance(r, list) and len(r) == len(labels) and all(is_scalar(c) for c in r) for r in rows):
            names = unique_names(labels)
            where = ".".join(str(x) for x in path + (data[0],))
            return where, [dict(zip(names, r)) for r in rows]
    return None


def keyed_rows(d, min_entries=3):
    """Layout 6: one row per entry of an object whose values share their keys, or whose keys are dates. None if it is not."""
    if len(d) < min_entries:
        return None
    keys = list(d)
    vals = list(d.values())
    date_keys = False
    probe = parse_dates(keys, "")
    if sum(v is not None for v in probe.values.values()) >= 0.9 * len(keys):
        date_keys = True
    if all(isinstance(v, dict) and v for v in vals):
        union = set().union(*[set(v) for v in vals])
        share = sum(len(set(v) & union) / len(union) for v in vals) / len(vals)
        if share < 0.8:
            return None
        kc = "date" if date_keys else "key"
        while kc in union:
            kc = "_" + kc
        return [{kc: k, **flatten(v)} for k, v in d.items()]
    if date_keys and all(is_scalar(v) for v in vals):
        return [{"date": k, "value": v} for k, v in d.items()]
    return None


def find_keyed(obj):
    best = None
    for path, d in dict_levels(obj):
        rows = keyed_rows(d)
        if rows and (best is None or len(rows) > len(best[1])):
            best = (".".join(str(x) for x in path) or "(root)", rows)
    return best


def table_rows(rows, key=None, layout=None):
    """A list of lists as records. The first row may be a header (R3 test)."""
    width = max(len(r) for r in rows)
    srows = [[scalar_str(c) for c in r] + [""] * (width - len(r)) for r in rows]
    info = decide_header(srows) if len(rows) > 1 else {"header": False, "spread": None, "confirmed": False}
    if layout is not None:
        layout.header_info = info
    if info["header"]:
        names = unique_names(srows[0])
        body = rows[1:]
    else:
        names = [f"col{i + 1}" for i in range(width)]
        if key and width == 2:
            names[1] = str(key)
        body = rows
    return [{names[i]: (r[i] if i < len(r) else None) for i in range(width)} for r in body]


def sibling_columns(obj, path, table):
    """Tables next to the loaded one with the same length and identical first elements become further columns."""
    parent = get_path(obj, ".".join(path[:-1])) if len(path) > 1 else obj
    first = [r[0] for r in table]
    extra = {}
    for k, v in parent.items():
        if k != path[-1] and table_list(v) and len(v) == len(table) and len(v[0]) == 2 and [r[0] for r in v] == first:
            extra[str(k)] = [r[1] for r in v]
    return extra


def loaded_table(obj, cand, L):
    path = cand[0].split(".")
    table = get_path(obj, cand[0])
    rows = table_rows(table, path[-1], L)
    if len(table[0]) == 2 and not L.header_info["header"]:
        for name, vals in sibling_columns(obj, path, table).items():
            for r, v in zip(rows, vals):
                r[name] = v
            L.joined.append(name)
    return rows


def rows_from_value(v, L, key=None):
    """Rows for one JSON value that is known to hold the records."""
    if isinstance(v, dict):
        keys = columnar_keys(v)
        if keys:
            return columns_to_rows(v, keys)
        nd = find_names_data(v)
        if nd:
            return nd[1]
        found = keyed_rows(v)
        if found:
            L.notes.append({"action": "keyed_object_to_rows", "column": None, "count": len(found), "examples": [str(next(iter(v)))]})
            return found
        return [flatten(v)]
    if isinstance(v, list):
        if v and all(isinstance(i, dict) for i in v):
            return [flatten(i) for i in v]
        if v and all(isinstance(i, list) for i in v):
            return table_rows(v, key, L)
        return [{"value": i} for i in v]
    raise EtlError("extract", "the JSON has no list of records", "Supply a CSV, or give --records.")


def meta_objects(obj, records_path):
    """Objects up to 3 levels deep that are not inside the records, for the completeness checks (R5)."""
    rec = tuple(records_path.split(".")) if records_path and not records_path.startswith("(") else None
    out = []
    for path, d in dict_levels(obj, 3, rec):
        on_path = rec is not None and len(path) < len(rec) and rec[:len(path)] == path
        out.append({"path": path, "obj": d, "key": norm_key(path[-1]) if path else "", "top": not path, "on_path": on_path})
    return out


def check_collapse(obj, L):
    """Disclose when 2 rows or fewer were loaded but the JSON holds a big unused list or object (R4)."""
    if len(L.rows) > 2:
        return
    big = []
    if isinstance(obj, dict) and L.path not in ("(columns)",):
        loaded = tuple(L.path.split(".")) if L.path and not L.path.startswith("(") else None

        def walk(v, path):
            if loaded is not None and path[:len(loaded)] == loaded:
                return
            if path and isinstance(v, (dict, list)) and len(v) >= 10:
                kids = list(v.values()) if isinstance(v, dict) else list(v)
                if L.name != "single" or isinstance(v, list) or sum(isinstance(c, (dict, list)) for c in kids) >= 0.8 * len(kids):
                    big.append((".".join(str(x) for x in path), len(v)))
                    return
            for k, c in (v.items() if isinstance(v, dict) else enumerate(v) if len(path) < 5 else []):
                if isinstance(c, (dict, list)):
                    walk(c, path + (k,))

        walk(obj, ())
    for r in L.rows:
        for k, c in r.items():
            if isinstance(c, str) and c.startswith("["):
                try:
                    n = len(json.loads(c))
                except ValueError:
                    continue
                if n >= 10:
                    big.append((f"the cell `{k}`", n))
    if big:
        shown = ", ".join(f"{p} ({n} entries)" for p, n in big[:5])
        L.limits.append(f"only {len(L.rows)} row(s) were loaded, but the JSON also holds {shown}; if that is the real data, "
                        "convert it to CSV and rerun")


def json_rows(obj, records):
    """Pick the records in a parsed JSON value (layouts R4, first match wins). Returns a Layout."""
    L = Layout()
    cands = candidates(obj)
    if records:
        sub = get_path(obj, records)
        L.path, L.name = records, "records"
        L.rows = rows_from_value(sub, L, records.split(".")[-1])
        L.meta = meta_objects(obj, records)
    elif isinstance(obj, dict):
        found = sorted([c for c in cands if c[1] == "objects" and c[0].split(".")[0].lower() not in ("error", "errors")],
                       key=lambda t: -t[2])
        if found:
            L.path, L.name = found[0][0], "objects"
            L.rows = [flatten(i) for i in get_path(obj, L.path)]
        else:
            auto_dict_layout(obj, cands, L)
        if L.name in ("objects", "names+data", "table") or (L.name == "columns" and not L.path.startswith("(")):
            L.meta = meta_objects(obj, L.path)
    else:
        auto_list_layout(obj, L)
    chosen = L.path
    L.others = [c for c in cands if c[0] != chosen and not (chosen and c[0].startswith(chosen + ".")) and c[0] not in L.joined]
    check_collapse(obj, L)
    return L


def auto_list_layout(obj, L):
    if not isinstance(obj, list):
        raise EtlError("extract", "the JSON has no list of records", "Supply a CSV, or give --records.")
    if obj and all(isinstance(i, dict) for i in obj):
        L.name, L.rows = "objects", [flatten(i) for i in obj]
        return
    inner = [i for i in obj if list_of_dicts(i)]
    dicts = [i for i in obj if isinstance(i, dict)]
    if len(inner) == 1 and len(inner) + len(dicts) == len(obj) and dicts:
        L.name, L.path = "meta+records", "(list)"
        L.rows = [flatten(i) for i in inner[0]]
        L.meta = [{"path": (), "obj": d, "key": "", "top": False, "on_path": False, "layout2": True} for d in dicts]
        return
    if obj and all(isinstance(i, list) for i in obj):
        L.name, L.rows = "lists", table_rows(obj, None, L)
        return
    L.name, L.rows = "values", [{"value": i} for i in obj]


def auto_dict_layout(obj, cands, L):
    """Layouts 3 to 7 for a top-level object with no list of objects."""
    nd = find_names_data(obj)
    if nd:
        L.name, L.path, L.rows = "names+data", nd[0], nd[1]
        return
    keys = columnar_keys(obj)
    if keys and len(obj[keys[0]]) > 0:
        L.name, L.path, L.rows = "columns", "(columns)", columns_to_rows(obj, keys)
        return
    if obj.get("error") or obj.get("errors") or (
            "message" in obj and not any(isinstance(v, list) for k, v in obj.items() if k != "message")):
        raise EtlError("extract", "the response is an error message, not data: " + redact(scalar_str(
            obj.get("error") or obj.get("errors") or obj.get("message"))[:120]),
            "Check the URL and credentials, or supply the data directly.")
    for k in EMPTY_KEYS:
        if isinstance(obj.get(k), list) and not obj[k]:
            raise no_records(k)
    if keys is not None:
        L.name, L.path, L.rows = "columns", "(columns)", []
        return
    cols, empties = [], []
    nested_search(obj, "", 1, True, cols, empties)
    if cols:
        cols.sort(key=lambda t: -t[1])
        L.name, L.path = "columns", cols[0][0]
        table = get_path(obj, L.path)
        L.rows = columns_to_rows(table, columnar_keys(table))
        return
    if empties:
        raise no_records(empties[0])
    tables = sorted([c for c in cands if c[1] == "table"], key=lambda t: -t[2])
    if tables:
        L.name, L.path = "table", tables[0][0]
        L.rows = loaded_table(obj, tables[0], L)
        return
    keyed = find_keyed(obj)
    if keyed:
        L.name, L.path, L.rows = "keyed", keyed[0], keyed[1]
        L.notes.append({"action": "keyed_object_to_rows", "column": None, "count": len(keyed[1]), "examples": [keyed[0]]})
        return
    L.name, L.path, L.rows = "single", "(single object)", [flatten(obj)]


# ---------------------------------------------------------------- delimited text, header and title rows (R3)
DELIMS = {"tab": "\t", "comma": ",", "semicolon": ";"}


def share_numdate(values):
    """Share of the non-missing values that read as a number or a date (placeholder words such as 'unknown' count as
    fitting when at least half the values do); None when there are no values."""
    vals = [v.strip() for v in values if v is not None and v.strip().lower() not in MISSING]
    if not vals:
        return None
    uniq = list(dict.fromkeys(vals))
    nums, dates = parse_numbers(uniq), parse_dates(uniq, "")
    good = {u for u in uniq if nums.values.get(u) is not None or dates.values.get(u) is not None}
    share = sum(v in good for v in vals) / len(vals)
    bad = [u for u in uniq if u not in good]
    if 0.5 <= share < 0.9 and len(bad) <= 3 and not any(re.search(r"\d", b) for b in bad):
        return 1.0
    return share


def is_period_cell(cell):
    c = cell.strip()
    if re.fullmatch(r"(?:19|20)\d{2}", c):
        return ("y", float(c))
    if not c or re.fullmatch(r"\d+(?:\.\d+)?", c):
        return None
    d = parse_dates([c], "").values.get(c)
    return ("d", d) if d is not None else None


def rising_constant(points):
    """Years or dates that rise by a constant step (days, or whole months for dates)."""
    if len(points) < 2:
        return False
    if points[0][0] == "y":
        diffs = [b[1] - a[1] for a, b in zip(points, points[1:])]
        return diffs[0] > 0 and len(set(diffs)) == 1
    ds = [p[1] for p in points]
    days = [(b - a).days for a, b in zip(ds, ds[1:])]
    months = [(b.year - a.year) * 12 + b.month - a.month for a, b in zip(ds, ds[1:])]
    if days[0] > 0 and len(set(days)) == 1:
        return True
    return months[0] > 0 and len(set(months)) == 1 and len({d.day for d in ds}) == 1


def periods_in_first_row(first, later):
    """Column names such as 2021, 2022, 2023: periods spread across columns (R3 exception). Returns the cells or None."""
    cells = [c.strip() for c in first]
    joint = parse_dates([c for c in dict.fromkeys(cells) if c and not re.fullmatch(r"\d+(?:\.\d+)?", c)], "").values   # together, so 13/01 settles 01/02
    pts = [(j, ("d", joint[c]) if joint.get(c) is not None else is_period_cell(c)) for j, c in enumerate(cells)]
    pts = [(j, p) for j, p in pts if p]
    labels = [(j, MON_YY_RE.fullmatch(c)) for j, c in enumerate(cells)]
    labels = [(j, (two_digit_year(int(m["n"])), mon_number(m["mon"]))) for j, m in labels if m]
    if len(labels) >= 3 and all(b[0] * 12 + b[1] - a[0] * 12 - a[1] == 1 for (_, a), (_, b) in zip(labels, labels[1:])):
        return [first[j] for j, _ in labels]   # Jan-23, Feb-23, ...
    for kind in ("y", "d"):
        sel = [(j, p) for j, p in pts if p[0] == kind]
        if len(sel) >= 2 and rising_constant([p for _, p in sel]):
            if len(sel) == len(first):
                flat = [c for r in later for c in r]
                period_like = [bool(is_period_cell(c)) for c in flat if c.strip()]
                if period_like and sum(period_like) / len(period_like) >= 0.9:
                    return None
            return [first[j] for j, _ in sel]
    months = [c for c in first if MONTH_NAME_RE.fullmatch(c.strip())]
    return months if len({mon_number(c.strip()) for c in months}) >= 3 else None


def counts_up(vals):
    return len(vals) >= 2 and None not in vals and all(b - a == 1 for a, b in zip(vals, vals[1:]))


def decide_header(rows):
    """Is the first row a header? One shared test for text, Excel and JSON lists of lists (R3).
    Returns {'header': bool, 'confirmed': bool, 'spread': [names] or None}."""
    first, later = rows[0], rows[1:501]
    if not later:
        return {"header": True, "confirmed": True, "spread": None}
    spread = periods_in_first_row(first, later)
    if spread:
        return {"header": True, "confirmed": True, "spread": spread}
    nums = [loose_float(c) for c in first[1:]]
    if first[0].strip() and loose_float(first[0]) is None and len(nums) >= 3 and None not in nums and nums == list(range(int(nums[0]), int(nums[0]) + len(nums))) \
            and nums[0] in (0, 1) and not any(counts_up([loose_float(c) for c in r[1:]]) for r in later):
        return {"header": True, "confirmed": True, "spread": None}   # Question,1,2,3,4,5: a scale, not data
    head_votes = data_votes = 0
    for j, cell in enumerate(first):
        col = [r[j] for r in later if j < len(r)]
        share = share_numdate(col)
        if share is None:
            continue
        cell = cell.strip()
        if share >= 0.9:
            cell_nd = bool(cell) and cell.lower() not in MISSING and share_numdate([cell]) == 1.0
            if cell_nd:
                data_votes += 1
            else:
                head_votes += 1
        elif cell and cell in {c.strip() for c in col}:
            data_votes += 1
    if head_votes:
        return {"header": True, "confirmed": True, "spread": None}
    if data_votes:
        return {"header": False, "confirmed": True, "spread": None}
    return {"header": True, "confirmed": False, "spread": None}


def skip_title_rows(rows):
    """Number of leading rows that fill far fewer cells than the typical row (title lines above the table)."""
    fills = [sum(1 for c in r if str(c).strip()) for r in rows]
    if len(rows) < 3:
        return 0
    typical = statistics.median(fills)
    if typical < 2:
        return 0
    i = 0
    while i < min(20, len(rows) - 1) and fills[i] <= typical / 2:
        if fills[i] and not str(rows[i][0]).strip() and i:   # `,Total` over a column of amounts is the header, not a title
            break
        i += 1
    return i


def title_notes(skipped_rows):
    if not skipped_rows:
        return [], []
    texts = [clip(" ".join(str(c).strip() for c in r if str(c).strip())) for r in skipped_rows]
    note = {"action": "skipped_title_rows", "column": None, "count": len(texts), "examples": texts[:5]}
    limit = f"{len(texts)} title row(s) above the table were skipped: " + "; ".join(f"`{t}`" for t in texts[:3])
    return [note], [limit]


def text_table(text):
    """Parse delimited text. Returns (rows, format name, notes, limits)."""
    lines = text.splitlines()
    if not any(l.strip() for l in lines):
        raise EtlError("extract", "the source is empty", "Supply data.", 4)
    sep_re = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")

    def pipe_rows():
        first = next(l for l in lines if l.strip())
        outer = first.lstrip().startswith("|")
        out = []
        for n, l in enumerate(lines, 1):
            if not l.strip() or ("|" in l and sep_re.match(l) and "-" in l):
                continue
            if outer:
                l = l.strip()
                if l.startswith("|"):
                    l = l[1:]
                if l.endswith("|"):
                    l = l[:-1]
            out.append((n, next(csv.reader([l], delimiter="|"))))
        return out

    def space_rows():
        return [(n, re.split(r"\s{2,}", l.strip())) for n, l in enumerate(lines, 1) if l.strip()]

    def csv_rows(d):
        rd = csv.reader(io.StringIO(text), delimiter=d)
        out = []
        try:
            for r in rd:
                if r:
                    out.append((rd.line_num, r))
        except csv.Error:
            return []
        return out

    cands = [(name, lambda d=d: csv_rows(d)) for name, d in DELIMS.items()] + [("pipe", pipe_rows), ("spaces", space_rows)]
    best, best_frac = None, 0.0
    for name, fn in cands:
        rows = fn()
        counts = [len(r) for _, r in rows]
        if not counts:
            continue
        mode = max(set(counts), key=counts.count)
        if mode < 2:
            continue
        frac = counts.count(mode) / len(counts)
        if frac > best_frac + 1e-9:
            best, best_frac = (name, rows), frac
    if best is None:
        best = whitespace_rows(lines) or ("single", [(n, [l.strip()]) for n, l in enumerate(lines, 1) if l.strip()])
    name, rows = best
    if name in DELIMS:   # an unclosed quote swallows the following lines into one cell
        prev = 0
        for n, r in rows:
            for cell in r:
                body = cell.split("\n")
                if len(body) >= 3 and sum(DELIMS[name] in x and has_number(x.split(DELIMS[name])) for x in body) >= 2:
                    raise EtlError("extract", f"an unclosed quote near source line {prev + 1} swallowed the following lines into one cell",
                                   "Remove or close the stray quote and rerun.")
            prev = n
    k = skip_title_rows([r for _, r in rows])
    notes, limits = title_notes([r for _, r in rows[:k]])
    rows = rows[k:]
    header = rows[0][1]
    ncol = len(header)
    if len(rows) > 1 and not any(c.strip() for _, r in rows[1:] for c in r):
        raise EtlError("extract", "the source holds a header but no records", "Check the export or filter, or supply a different source.", 4)
    if name in ("spaces", "whitespace") and len(rows) > 2 and all(len(r) == ncol + 1 for _, r in rows[1:]):
        idx = [r[0] for _, r in rows[1:]]
        if all(x.isdigit() for x in idx) and [int(x) for x in idx] in (list(range(len(idx))), list(range(1, len(idx) + 1))):
            rows = [rows[0]] + [(n, r[1:]) for n, r in rows[1:]]   # a pasted pandas printout: its unnamed index column
            notes.append({"action": "dropped_index_column", "column": None, "count": len(idx), "examples": idx[:3]})
    under, first = [], len(rows)
    while first > 3 and not has_number(rows[first - 1][1][1:]) and (len(rows[first - 1][1]) != ncol or NOTE_RE.match(rows[first - 1][1][0].strip())) and (sum(bool(c.strip()) for c in rows[first - 1][1]) == 1 or is_note(rows[first - 1][1][0])):
        first -= 1
    first += notes_from([r[1][0] for r in rows[first - 1:]])
    if first < len(rows):
        under = [clip(" ".join(c.strip() for c in r[1] if c.strip()), 60) for r in rows[first:]]
        del rows[first:]
    if under:
        notes.append({"action": "removed_notes_under_table", "column": None, "count": len(under), "examples": under[:5]})
        limits.append("text under the table was not counted as data: " + ", ".join(f"`{x}`" for x in under[:3]))
    bad = [n for n, r in rows[1:] if len(r) != ncol]
    if len(rows) > 1 and len(bad) > 0.10 * (len(rows) - 1):
        raise EtlError("extract", f"{len(bad)} of {len(rows) - 1} rows have a different number of columns than the header "
                       f"(first lines: {bad[:5]})", "Fix the layout or convert the source to CSV.")
    sep = {**DELIMS, "pipe": "|", "spaces": "  "}.get(name, " ")
    fixed = []
    for n, r in rows:
        if len(r) < ncol:
            r = r + [""] * (ncol - len(r))
        elif len(r) > ncol:
            r = r[:ncol - 1] + [sep.join(r[ncol - 1:])]
        fixed.append(r)
    if name == "whitespace":
        notes.append({"action": "split_on_whitespace", "column": None, "count": len(fixed), "examples": ["single spaces separate the columns"]})
    if bad:
        notes.append({"action": "fix_row_width", "column": None, "count": len(bad), "examples": bad[:5]})
    return fixed, name, notes, limits


def whitespace_rows(lines):
    """Single-space tables ('date sales' / '2024-01-01 100'): only when every line splits into the same 2+ cells."""
    rows = [(n, l.split()) for n, l in enumerate(lines, 1) if l.strip()]
    counts = {len(r) for _, r in rows}
    if len(rows) < 4 or len(counts) != 1 or counts == {1}:
        return None
    width = counts.pop()
    for j in range(width):
        share = share_numdate([r[j] for _, r in rows[1:]])
        if share is not None and share >= 0.9:
            return "whitespace", rows
    return None


def header_messages(info, names, has_body=True):
    """Notes and limits for a header decision (no header row, periods across columns, header not confirmed)."""
    notes, limits = [], []
    if info["header"]:
        if info["spread"]:
            notes.append({"action": "periods_across_columns", "column": None, "count": len(info["spread"]), "examples": info["spread"][:5]})
            limits.append(f"the columns {join_names(info['spread'], 6)} look like periods spread across columns, so trends over them "
                          "were not tested; convert the table to one row per period to test them")
        if not info["confirmed"] and has_body:
            notes.append({"action": "header_not_confirmed", "column": None, "count": 1,
                          "examples": ["no column held numbers or dates to compare with; the first row was used as the header"]})
    else:
        notes.append({"action": "no_header_row", "column": None, "count": 1, "examples": ["columns named col1, col2, ..."]})
        limits.append("the first row looks like data, not a header, so columns were named " + ", ".join(f"`{n}`" for n in names[:4])
                      + (", ..." if len(names) > 4 else "") + "; rename them if you know what they are")
    return notes, limits


def build_table(rows, raw=None):
    """Header decision and column names for a list of equal-width string rows.
    Returns (DataFrame of strings, notes, limits, typed column names)."""
    info = decide_header(rows)
    if info["header"]:
        names, body, rawb = unique_names(rows[0]), rows[1:], (raw[1:] if raw else None)
    else:
        names, body, rawb = [f"col{i + 1}" for i in range(len(rows[0]))], rows, raw
    notes, limits = header_messages(info, names, bool(body))
    df = pd.DataFrame({n: [r[i] for r in body] for i, n in enumerate(names)}, dtype=str)
    typed = set()
    if rawb:
        for i, n in enumerate(names):
            present = [r[i] for r in rawb if i < len(r) and r[i] is not None and r[i] != ""]
            if present and all(is_typed_number(v) for v in present):
                typed.add(n)
    return df, notes, limits, typed


def cell_text(c):
    if c is None:
        return ""
    if isinstance(c, (dt.datetime, dt.date, dt.time)):
        return c.isoformat(sep=" ") if isinstance(c, dt.datetime) else str(c)
    return scalar_str(c)


def sheet_rows(ws):
    return [list(r) for r in ws.iter_rows(values_only=True) if any(c is not None and str(c).strip() != "" for c in r)]


def read_excel(path):
    """First sheet with data. Returns (df, extra) with the sheet name, other sheets that hold data, notes, limits, typed."""
    try:
        import openpyxl
    except ImportError:
        raise EtlError("extract", "reading .xlsx needs the openpyxl package, which is not installed",
                       "Install openpyxl (pip install openpyxl) or export the sheet to CSV.")
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        chosen, raw, others = None, None, []
        for ws in wb.worksheets:
            if chosen is None:
                rows = sheet_rows(ws)
                if rows:
                    chosen, raw = ws.title, rows
            elif any(any(c is not None and str(c).strip() != "" for c in r) for r in ws.iter_rows(values_only=True)):
                others.append(ws.title)
    finally:
        wb.close()
    if raw is None:
        raise EtlError("extract", "the workbook has no data", "Supply a different file.", 4)
    width = max(len(r) for r in raw)
    raw = [r + [None] * (width - len(r)) for r in raw]
    texts = [[cell_text(c) for c in r] for r in raw]
    k = skip_title_rows(texts)
    notes, limits = title_notes(texts[:k])
    df, n2, l2, typed = build_table(texts[k:], raw[k:])
    extra = {"sheet": chosen, "other_sheets": others, "notes": notes + n2, "limits": limits + l2, "typed": typed}
    return df, extra


# ---------------------------------------------------------------- completeness (R5)
TOTAL_NAMED = ["totalcount", "totalresults", "totalrecords", "totalitems", "totalelements", "totalsize"]
HAS_MORE = {"hasmore", "hasnext", "hasnextpage", "truncated", "istruncated", "incompleteresults", "exceededtransferlimit"}
PAGE_COUNTS = {"totalpages", "pagecount", "numpages", "lastpage", "pages"}
CURSOR_KEYS = {"nextcursor", "nextpagetoken", "nexttoken", "continuation", "continuationtoken", "cursor", "nextpagecursor"}
NEXT_KEYS = {"next", "nexturl", "nextpage", "nextlink", "nextrecordsurl", "nextpageurl"}
NEXT_ANY_RE = re.compile(r"next.*(?:page|cursor|token|link|url|uri|href|marker|offset|key)|lastevaluatedkey")
PAGING_KEYS = {"page", "perpage", "pagesize", "limit", "offset"} | NEXT_KEYS | HAS_MORE | PAGE_COUNTS | {"islastpage"}
BARE_TOTAL_PLACES = {"meta", "metadata", "info", "pagination", "paging", "page", "pageinfo", "links", "hits"}
REQUEST_NAMES = {"page", "per_page", "perpage", "page_size", "pagesize", "limit", "offset", "skip", "top"}
MAX_PAGES_DEFAULT = 50


def meta_key(key):
    """norm_key without the OData prefix (@odata.nextLink, odata.count)."""
    return re.sub(r"^@?odata\.", "", norm_key(key))


def whole_number(v):
    """A non-negative whole number, a string of digits, or an object holding one in `value`; else None."""
    if isinstance(v, bool):
        return None
    if isinstance(v, dict):
        return whole_number(v.get("value"))
    if isinstance(v, int):
        return v if v >= 0 else None
    if isinstance(v, float):
        return int(v) if v >= 0 and v == int(v) else None
    if isinstance(v, str) and re.fullmatch(r"\s*\d+\s*", v):
        return int(v)
    return None


def truthy_flag(v):
    return v is True or (isinstance(v, str) and v.strip().lower() == "true")


class Scan:
    """Paging signals found in the metadata objects of one response."""

    def __init__(self):
        self.totals, self.pagecounts, self.hasmore, self.cursors, self.nexts = [], [], [], [], []


def scan_meta(metas):
    s = Scan()
    for m in metas:
        d = m["obj"]
        bare_ok = m["top"] or m["on_path"] or m["key"] in BARE_TOTAL_PLACES or m.get("layout2")
        nk = {meta_key(k): k for k in d}
        for key, k in nk.items():
            v = d[k]
            beside = bool(set(nk) & PAGING_KEYS - {key})
            n = whole_number(v)
            if key in TOTAL_NAMED and n is not None:
                s.totals.append((TOTAL_NAMED.index(key), n, k, False, True))
            elif key == "total" and bare_ok and n is not None:
                s.totals.append((6, n, k, True, beside))
            elif key == "count" and bare_ok and n is not None:
                s.totals.append((7, n, k, False, True))
            elif key in PAGE_COUNTS and n is not None and (beside or key not in ("pages", "pagecount")):
                s.pagecounts.append((k, n))
            elif key in HAS_MORE and truthy_flag(v):
                s.hasmore.append(k)
            elif key == "islastpage" and v is False:
                s.hasmore.append(k)
            elif key in CURSOR_KEYS and v not in (None, "", False, 0, [], {}):
                s.cursors.append(k)
            elif key in NEXT_KEYS and v not in (None, "", False, 0, [], {}):
                s.nexts.append((k, v))
            elif key == "done" and v is False and set(nk) & {"totalsize", "nextrecordsurl"}:
                s.hasmore.append(k)
            elif key == "offset" and isinstance(v, str) and v.strip() and n is None:
                s.cursors.append(k)   # Airtable style: a text offset is a cursor for the next page
            elif NEXT_ANY_RE.fullmatch(key) and v not in (None, "", False, 0, [], {}):
                s.cursors.append(k)
    s.totals.sort(key=lambda t: t[0])
    return s


def next_candidate(hdrs, scan):
    """URL or path of the next page: a Link header, else a `next` link in the JSON metadata."""
    link = hdrs.get("Link", "") if hdrs else ""
    m = re.search(r'<([^>]+)>\s*;\s*rel="?next"?', link)
    if m:
        return m.group(1)
    for _, v in scan.nexts:
        if isinstance(v, dict):
            v = v.get("href")
        if isinstance(v, str) and re.match(r"(https?://|/|\?)", v):
            return v
    return None


def column_sum_match(df, total):
    """Name of a numeric non-identifier column whose sum equals total (within 0.01), else None."""
    for c in df.columns:
        if is_name_id(c):
            continue
        vals = pd.to_numeric(df[c].str.replace(",", "", regex=False), errors="coerce")
        if vals.notna().sum() >= 0.9 * len(df) and abs(float(vals.sum()) - total) <= 0.01:
            return c
    return None


def judge_total(first, header_total, n, df, is_file):
    """Reported total, the reasons it gives, and notes. Returns (reported_total, reasons, limits, total_seen_no_greater)."""
    cand = (0, header_total, "X-Total-Count", False, True) if header_total is not None else (first.totals[0] if first.totals else None)
    if cand is None:
        return None, [], [], False
    _, val, key, bare, beside = cand
    if val > n:
        if bare and not beside:
            col = column_sum_match(df, val)
            if col:
                return None, [], [f"`{key}` is {val}, which equals the sum of `{col}`, so it was read as an amount, not a record count"], False
            return val, [f"the source reports {key} {val} but {n} records were received (a bare `{key}` may count something other than records)"], [], False
        return val, [f"the source reports {key} {val} but {n} records were received"], [], False
    return val, [], [], cand[0] <= 6


def judge_signals(last, pages_read, skip_pages_and_next, is_file):
    reasons = []
    if not skip_pages_and_next:
        for k, n in last.pagecounts:
            if n > pages_read:
                reasons.append(f"the source says there are {n} pages (`{k}`) but only {pages_read} {'was' if pages_read == 1 else 'were'} read")
        if is_file and last.nexts:
            reasons.append(f"a next link is present (`{last.nexts[0][0]}`), so a further page exists that this file does not hold")
    reasons += [f"the response says more data exists (`{k}`)" for k in last.hasmore]
    reasons += [f"a `{k}` value was returned but cursor paging is not followed" for k in last.cursors]
    return reasons


def requested_names(src, params):
    q = [k for k, _ in urllib.parse.parse_qsl(urllib.parse.urlsplit(src).query, keep_blank_values=True)] + list(params)
    out = []
    for k in q:
        if k.lstrip("$").lower() in REQUEST_NAMES and k not in out:
            out.append(k)
    return out


# ---------------------------------------------------------------- extract
class Parsed:
    def __init__(self):
        self.df, self.fmt, self.typed, self.layout, self.obj = None, "", set(), None, None
        self.notes, self.limits, self.delimiter, self.partial_error = [], [], None, None


def layout_limits(L):
    out = list(L.limits)
    if L.others:
        shown = ", ".join(f"`{p}` ({n} {'rows' if kind != 'columns' else 'values per column'})" for p, kind, n in L.others[:5])
        more = f" and {len(L.others) - 5} more" if len(L.others) > 5 else ""
        out.append(f"other lists or tables in the JSON were not loaded: {shown}{more}; the records came from "
                   f"`{L.path or '(top level)'}` (rerun with --records to use another)")
    if L.header_info:
        names = [c for c in (L.rows[0] if L.rows else {})]
        out += header_messages(L.header_info, names, bool(L.rows))[1]
    return out


def parse_json_payload(text, records):
    obj = json.loads(text)
    L = json_rows(obj, records)
    P = Parsed()
    P.fmt, P.layout, P.obj = "json", L, obj
    P.df, P.typed = rows_to_frame(L.rows) if L.rows else (pd.DataFrame(), set())
    P.notes, P.limits = list(L.notes), layout_limits(L)
    if isinstance(obj, dict) and L.rows and L.path and not L.path.startswith("("):
        if obj.get("error") or obj.get("errors"):
            P.partial_error = redact(scalar_str(obj.get("error") or obj.get("errors"))[:120])
        if isinstance(get_path(obj, L.path), dict):
            rest = [k for k in obj if k != L.path.split(".")[0]]
            if rest:
                P.notes.append({"action": "other_top_level_fields_not_loaded", "column": None, "count": len(rest), "examples": rest[:5]})
    return P


def json_lines(text):
    """Objects from JSON Lines. Up to 5% bad lines (or one) are skipped and returned by number; more raises JSONDecodeError."""
    objs, bad, err = [], [], None
    for n, l in enumerate(text.splitlines(), 1):
        if l.strip():
            try:
                objs.append(json.loads(l))
            except json.JSONDecodeError as e:
                bad.append(n)
                err = e
    if bad and (len(objs) < 2 or len(bad) > max(1, 0.05 * len(objs))):
        raise err
    return objs, bad


def key_value_blocks(text):
    """Records written as repeated `key: value` lines. Returns what text_table returns, or None."""
    pairs = [re.fullmatch(r"\s*([A-Za-z][\w .\-]{0,39}?)\s*[:=]\s*(.*)", l) for l in text.splitlines() if l.strip()]
    if len(pairs) < 4 or not all(pairs):
        return None
    pairs = [(m.group(1), m.group(2).strip()) for m in pairs]
    first = pairs[0][0]
    if sum(k == first for k, _ in pairs) < 2:
        return None
    recs = []
    for k, v in pairs:
        if k == first:
            recs.append({})
        if k in recs[-1]:
            return None
        recs[-1][k] = v
    names = list(dict.fromkeys(k for k, _ in pairs))
    note = {"action": "key_value_records", "column": None, "count": len(recs), "examples": names[:5]}
    return [names] + [[r.get(n, "") for n in names] for r in recs], "key-value", [note], []


def looks_like_prose(rows):
    """Sentences rather than a table: long cells from the first row on and hardly any numbers or dates."""
    cells = [c.strip() for r in rows[:200] for c in r if c.strip()]
    if not cells or len(rows[0]) > 3:
        return False
    words = [len(c.split()) for c in cells]
    head = [len(c.split()) for c in rows[0] if c.strip()] or [0]
    return min(head) >= 3 and sum(words) / len(words) >= 3 and not any(re.fullmatch(r"[\d.,:/%$-]+", c) for c in cells)


def parse_payload(text, hint_ext, records, ctype=""):
    if looks_html(text, ctype):
        raise EtlError("extract", "received HTML (a web page), not data",
                       "Supply a CSV or JSON file, a direct data URL, or paste the rows.")
    s = text.lstrip()
    must_be_json = hint_ext == ".json" or "json" in ctype.lower()
    json_err = None
    if s[:5] == "%PDF-" or s[:5] == "{\\rtf":
        raise EtlError("extract", "received a PDF or rich-text document, not data", "Export the table to CSV or Excel, or paste its rows.")
    if s[:1] in ("{", "[") or must_be_json:
        try:
            return parse_json_payload(text, records)
        except json.JSONDecodeError as e:
            json_err = e
    if hint_ext in (".jsonl", ".ndjson") or s[:1] == "{":
        try:
            objs, bad_lines = json_lines(text)
            L = json_rows(objs, records)
            P = Parsed()
            P.fmt, P.layout = "jsonl", L
            P.df, P.typed = rows_to_frame(L.rows)
            P.limits = layout_limits(L)
            if bad_lines:
                P.limits.append(f"{len(bad_lines)} line(s) were not valid JSON and were skipped (line {', '.join(map(str, bad_lines[:5]))}); the file may be cut off")
            return P
        except json.JSONDecodeError:
            pass
    if json_err is not None and must_be_json:
        raise EtlError("extract", f"the source is labelled JSON but is not valid JSON (line {json_err.lineno}, column {json_err.colno}: {json_err.msg})",
                       "Fix the JSON, or convert the source to CSV and rerun.")
    rows, fmt, notes, limits = key_value_blocks(text) or text_table(text)
    if len(rows) == 1 and len(rows[0]) >= 5 and share_numdate(rows[0]) == 1.0:
        rows = [["value"]] + [[c.strip()] for c in rows[0]]
        notes.append({"action": "single_line_as_column", "column": "value", "count": len(rows) - 1, "examples": []})
    if looks_like_prose(rows):
        raise EtlError("extract", "the source reads like ordinary text, not rows of data", "Supply a table, a data file, or a direct data URL.")
    P = Parsed()
    P.df, n2, l2, P.typed = build_table(rows)
    P.fmt, P.delimiter, P.notes, P.limits = "delimited:" + fmt, fmt, notes + n2, limits + l2
    return P


def fetch_pages(args, headers, params, meta, info):
    """Follow next links on one host. Returns the combined DataFrame; fills meta and info."""
    src = args.source
    p = urllib.parse.urlsplit(src)
    if params:
        q = urllib.parse.parse_qsl(p.query, keep_blank_values=True) + list(params.items())
        src = urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(q), ""))
    host = urllib.parse.urlsplit(src).netloc
    url, seen, frames, reasons = src, set(), [], []
    first_scan = last_scan = header_total = None
    repeated = False
    typed = None
    while url:
        seen.add(url)
        hdrs, body = http_get(url, headers, set(params))
        text, enc = decode(body)
        meta["encoding"] = enc
        P = parse_payload(text, "", args.records, hdrs.get("Content-Type", ""))
        meta["format"] = P.fmt
        L = P.layout
        if not frames:
            if L is not None and L.path is not None:
                meta["records_path"], meta["other_candidates"] = L.path, [c[0] for c in L.others]
            info["limits"] += P.limits
        if L is not None and L.path is not None and not args.records and not L.path.startswith("("):
            args.records = L.path
        info["notes"] += P.notes
        if P.partial_error:
            reasons.append("the response also contained an error field: " + P.partial_error)
        typed = P.typed if typed is None else typed & P.typed
        frames.append(P.df)
        scan = scan_meta(L.meta) if L is not None and L.name != "single" else Scan()
        if len(frames) == 1:
            first_scan = scan
            header_total = whole_number(hdrs.get("X-Total-Count")) if hdrs.get("X-Total-Count") else None
        last_scan = scan
        nxt = next_candidate(hdrs, scan)
        if nxt and urllib.parse.urlsplit(urllib.parse.urljoin(url, nxt)).netloc == host:
            nxt = urllib.parse.urljoin(url, nxt)
            if nxt in seen:
                repeated = True
                break
            if len(frames) >= args.max_pages:
                reasons.append(f"stopped at the {args.max_pages}-page limit")
                break
            url = nxt
        else:
            if nxt:
                reasons.append("a next page on a different host was not followed")
            elif scan.nexts:
                reasons.append("a next-page value was returned but it is not a URL or path, so it was not followed")
            break
    df = pd.concat(frames, ignore_index=True).fillna("") if len(frames) > 1 else frames[0]
    meta["pages"] = len(frames)
    info["typed"] = typed or set()
    total, why, notes, _ = judge_total(first_scan, header_total, len(df), df, False)
    meta["reported_total"] = total
    info["limits"] += notes
    reasons += why + judge_signals(last_scan, len(frames), False, False)
    meta["requested_subset"] = requested_names(args.source, params)
    return df, reasons


def fetch_file(args, ext, meta, info):
    src = args.source
    if not os.path.isfile(src):
        raise EtlError("extract", f"file not found: {src}", "Check the path.")
    if os.path.getsize(src) > MAX_BYTES:
        raise EtlError("extract", "file is larger than 500 MB", "Supply a subset.")
    if ext == ".xls":
        raise EtlError("extract", "old-style .xls workbooks are not supported", "Save the sheet as .xlsx or CSV and rerun.")
    if ext in (".xlsx", ".xlsm"):
        df, extra = read_excel(src)
        meta["format"], meta["encoding"], meta["sheet"] = "xlsx", "n/a", extra["sheet"]
        info["notes"] += extra["notes"]
        info["limits"] += extra["limits"]
        info["typed"] = extra["typed"]
        if extra["other_sheets"]:
            o = extra["other_sheets"]
            info["notes"].append({"action": "other_sheets_ignored", "column": None, "count": len(o), "examples": o[:5]})
            shown = ", ".join(f"`{x}`" for x in o[:5]) + (f" and {len(o) - 5} more" if len(o) > 5 else "")
            info["limits"].append(f"only the sheet `{extra['sheet']}` was read; {len(o)} other sheet(s) hold data and were not included: {shown}")
        return df, []
    with open(src, "rb") as f:
        text, enc = decode(f.read())
    meta["encoding"] = enc
    P = parse_payload(text, ext, args.records)
    meta["format"] = P.fmt
    info["notes"] += P.notes
    info["limits"] += P.limits
    info["typed"], info["delimiter"] = P.typed, P.delimiter
    reasons = []
    L = P.layout
    if L is not None:
        meta["records_path"], meta["other_candidates"] = L.path, [c[0] for c in L.others]
        if P.fmt == "json" and L.name != "single":
            scan = scan_meta(L.meta)
            n = len(P.df)
            total, why, notes, no_greater = judge_total(scan, None, n, P.df, True)
            meta["reported_total"] = total
            info["limits"] += notes
            if P.partial_error:
                reasons.append("the file also contained an error field: " + P.partial_error)
            reasons += why + judge_signals(scan, 1, no_greater, True)
        elif P.partial_error:
            reasons.append("the file also contained an error field: " + P.partial_error)
    return P.df, reasons


# ---------------------------------------------------------------- standard form: one row per observation
METRIC_NAMES = {"metric", "metrics", "measure", "measures", "kpi", "kpis", "indicator", "variable", "line item", "statistic", "parameter"}
VALUE_NAMES = {"value", "val", "values", "amount", "reading", "result", "measurement"}
MEASURE_LABEL = re.compile(r"\b(?:revenues?|sales|costs?|cogs|expenses?|profits?|income|margins?|ebitda?|tax(?:es)?|earnings|cash|assets?|liabilit(?:y|ies)|equity|debt|"
                           r"headcount|employees|customers|users|orders|units|visits|sessions|clicks|impressions|churn|conversions?|rate|ratio|average|avg|price|"
                           r"temp(?:erature)?|humidity|pressure|voltage|current|speed|weight|height|volume|percent|count|score)\b|%", re.I)


def measures_to_columns(df, info):
    """Revenue, Costs and Profit under one another in a single value column are different things: each becomes its own column,
    so they are never added together. When that can't be done, say so."""
    values = [c for c in df.columns if c.strip().lower() in VALUE_NAMES and is_amount(c, df[c].head(5000))]
    if len(values) != 1 or len(df) < 4:
        return df
    v, key = values[0], None
    for c in df.columns:
        labels = [x for x in df[c].unique() if x.strip()]
        if c == v or not 2 <= len(labels) <= 40 or len(labels) == len(df):
            continue
        hits = sum(bool(MEASURE_LABEL.search(x)) for x in labels)
        if c.strip().lower() in METRIC_NAMES or (hits >= 2 and hits >= 0.5 * len(labels)):
            key = c
            break
    if key is None:
        by = [(c, df[c].nunique()) for c in df.columns if c != v and 2 <= df[c].nunique() <= 40 and info.get("reshaped") and not is_period_cell(df[c].iat[0])]
        if len(by) == 1:
            size = pd.Series([loose_float(x) for x in df[v]], dtype=float).abs().groupby(df[by[0][0]].to_numpy()).median()
            size = size[size > 0]
            if len(size) > 1 and size.max() / size.min() > 20:
                info["limits"].append(f"`{by[0][0]}`: its rows differ greatly in size; if they are different measures rather than groups of one measure, "
                                      f"totals and averages of `{v}` across them mean nothing")
        return df
    others = [c for c in df.columns if c not in (key, v)]
    labels = [x for x in df[key].unique() if x.strip()]
    warn = f"`{key}`: holds different measures that share the column `{v}`, so totals, trends and outliers across all of `{v}` mean nothing; read them per `{key}`"
    if not others or (df[key].str.strip() == "").any() or df.duplicated(others + [key]).any() or set(labels) & set(others):
        info["limits"].append(warn)
        return df
    rows, rown = {}, info.get("rown", np.arange(1, len(df) + 1))
    for k, (ids, lab, val) in enumerate(zip(df[others].itertuples(index=False, name=None), df[key], df[v])):
        rows.setdefault(ids, (int(rown[k]), {}))[1][lab] = val
    if len(rows) * len(labels) > 2 * len(df):
        info["limits"].append(warn)
        return df
    info["rows_raw"] = info.get("rows_raw", len(df))
    info["rown"] = np.array([r for r, _ in rows.values()])
    if v in info["typed"]:
        info["typed"] = (info["typed"] - {v}) | set(labels)
    info["notes"].append({"action": "measures_to_columns", "column": key, "count": len(labels), "examples": [clip(x, 40) for x in labels[:5]]})
    return pd.DataFrame([list(ids) + [m.get(x, "") for x in labels] for ids, (_, m) in rows.items()], columns=others + labels, dtype=str)


def is_amount(name, col):
    """A numeric column that would be counted several times if its rows were repeated."""
    vals = [v for v in col if v != ""]
    toks = set(name_tokens(name))
    if not vals or toks & (ID_ANY | LABEL_LAST | {"id", "ids", "code", "key", "year", "yr"}):
        return False
    return sum(loose_float(v) is not None for v in dict.fromkeys(vals)) >= 0.5 * len(set(vals))


def expand_lists(df, info):
    """Records that each hold a list of records with amounts (orders in a customer) become one row per list entry."""
    found = {}
    for c in df.columns:
        vals = [v for v in df[c] if v != ""]
        if not vals or not all(v.lstrip().startswith("[") for v in vals):
            continue
        try:
            lists = [json.loads(v) if v else [] for v in df[c]]
        except ValueError:
            continue
        if any(lists) and all(isinstance(x, dict) for l in lists for x in l):
            found[c] = lists
    if len(found) != 1:
        return df
    (c, lists), = found.items()
    rest = [k for k in df.columns if k != c]
    items = [flatten(x) for l in lists for x in l]
    keys = list(dict.fromkeys(k for x in items for k in x))
    amounts = [k for k in keys if is_amount(k, [scalar_str(x[k]) for x in items[:2000] if x.get(k) is not None])]
    if not amounts or any(is_amount(k, df[k]) for k in rest):
        return df   # repeating the parent row would count its own amounts several times
    out, rown = [], []
    for i, l in enumerate(lists):
        for x in l:
            x = flatten(x)
            out.append([df[k].iat[i] for k in rest] + ["" if x.get(k) is None else scalar_str(x[k]) for k in keys])
            rown.append(i + 1)
    names = rest + [f"{c}.{k}" for k in keys]
    if len(set(names)) != len(names):
        return df
    info["typed"] |= {f"{c}.{k}" for k in keys if all(is_typed_number(x[k]) for x in items if x.get(k) is not None)}
    info["rown"], info["rows_raw"], info["expanded"] = np.array(rown), len(df), True
    info["notes"].append({"action": "expanded_nested_list", "column": c, "count": len(out), "examples": [f"{len(df)} records became {len(out)} rows, one per entry"]})
    empty = sum(not l for l in lists)
    if empty:
        info["limits"].append(f"{empty} record(s) had an empty `{c}` list, so they have no row in the expanded table")
    return pd.DataFrame(out, columns=names, dtype=str)


def digits(s):
    return re.sub(r"\D", "", s)


def year_column(c, s):
    return c.strip().lower() in ("year", "yr", "fiscal year", "fy") and s.str.strip().str.fullmatch(r"(?:FY ?)?(?:19|20)\d{2}").all()


def fy_years(df, info):
    """`FY2015` values become the year 2015; the fiscal shift is disclosed."""
    for c in df.columns:
        v = df[c].str.strip()
        filled = v[v != ""]
        if len(filled) >= 2 and filled.str.fullmatch(r"FY ?(?:19|20)\d{2}", case=False).all():
            df[c] = v.str.replace(r"^FY ?", "", regex=True, case=False)
            info["notes"].append({"action": "fiscal_year_prefix_removed", "column": c, "count": int(len(filled)), "examples": list(filled[:3])})
            info["limits"].append(f"`{c}`: fiscal years such as `{filled.iloc[0]}` were placed on the calendar year, so exact dates may be shifted although order and spacing are right")
    return df


def periods_to_rows(df, args, info):
    """Columns such as 2021, 2022, 2023 or Jan, Feb, Mar become one row per period."""
    cols = list(df.columns)
    body = df.head(500).to_numpy().tolist()
    spread = periods_in_first_row(cols, body)
    qs = [c for c in cols if re.fullmatch(r"Q[1-4]", c.strip(), re.I)]
    has_year = any(year_column(c, df[c]) for c in cols)
    if not spread and has_year and sorted(c.strip().upper() for c in qs) == ["Q1", "Q2", "Q3", "Q4"] and not any(re.fullmatch(r"Q\d+", c.strip(), re.I) for c in cols if c not in qs):
        spread = qs
    if not spread:
        return df
    cells = [v for r in df[spread].to_numpy().tolist() for v in r if v.strip()]
    if not cells or (share_numdate(cells[:2000]) or 0) < 0.8 or any(is_period_cell(v) for v in cells[:3] if not re.fullmatch(r"\d{4}", v.strip())):
        return df
    pre = Cleaner(df, args, info)   # totals, notes and repeated headers must go before the rows are multiplied
    pre.mark_sensitive()
    seen = len(pre.log), len(pre.limits)
    pre.trim_and_missing()
    pre.remove_blank_rows()
    pre.remove_footnotes()
    pre.remove_repeated_headers()
    pre.remove_totals()
    d, rown = pre.df, pre.rown
    keep = [c for c in cols if c not in spread]
    totals = [c for c in keep if c.strip().lower() in TOTAL_EXACT or re.search(r"\b(?:total|ytd|average|avg)\b", c, re.I)]
    dropped = [c for c in keep if c not in totals and is_amount(c, d[c])]
    keep = [c for c in keep if c not in totals and c not in dropped]
    if len(d) == 0 or {"period", "value"} & {c.lower() for c in keep}:
        return df
    info["notes"] += pre.log[seen[0]:]
    info["limits"] = [x for x in info["limits"] if "look like periods spread across columns" not in x] + pre.limits[seen[1]:]
    info["notes"] = [x for x in info["notes"] if x["action"] != "periods_across_columns"]
    read = parse_dates([c for c in spread if not re.fullmatch(r"\d{4}", c.strip())], "").values
    label = {}
    for c in spread:
        m = MON_YY_RE.fullmatch(c.strip())
        label[c] = (f"{two_digit_year(int(m['n']))}-{mon_number(m['mon']):02d}" if m else read[c].strftime("%Y-%m-%d") if read.get(c) is not None else c.strip())
    year = next((c for c in keep if year_column(c, d[c])), None)
    months = all(MONTH_NAME_RE.fullmatch(c.strip()) for c in spread)
    quarters = all(re.fullmatch(r"Q[1-4]", c.strip(), re.I) for c in spread)
    parts = []
    for c in spread:
        part = d[keep].copy()
        part["period"] = [f"{y}-{mon_number(c.strip()):02d}" for y in d[year]] if year and months else [digits(y) + "-" + c.strip().upper() for y in d[year]] if year and quarters else label[c]
        part["value"], part["_r"] = d[c], rown
        parts.append(part)
    long = pd.concat(parts, ignore_index=True)
    if year and (months or quarters):
        long, keep = long.drop(columns=year), [c for c in keep if c != year]
    if totals:
        info["notes"].append({"action": "left_out_total_columns", "column": None, "count": len(totals), "examples": totals[:5]})
    if dropped:
        info["limits"].append(f"{join_names(dropped)}: one amount per source row, which would repeat for every period, so it was left out of the reshaped "
                              "table and not analyzed; rerun with --as-is to look at it")
    note = f"{len(d)} rows with {len(spread)} period columns became {len(long)} rows"
    rown = long.pop("_r").to_numpy()
    if all(re.fullmatch(r"\d{4}", c.strip()) for c in spread) and "year" not in {c.lower() for c in keep}:
        long = long.rename(columns={"period": "year"})
    info["rown"], info["rows_raw"] = rown, len(df)
    info["typed"] = {c for c in info["typed"] if c in long.columns} | ({"value"} if set(spread) <= set(info["typed"]) and "value" in long.columns else set())
    info["reshaped"] = True
    info["notes"].append({"action": "periods_to_rows", "column": None, "count": len(spread), "examples": [note]})
    return long.astype(str)


def join_date_and_clock(df, args, info):
    """A date column and its clock column (Date + Time, Order Date + Order Time, Date + Hour) become one date-time column."""
    def stem(name, words):
        toks = name_tokens(name)
        return tuple(x for x in toks if x not in words) if set(toks) & words else None
    dates = [(c, stem(c, {"date", "day"})) for c in df.columns]
    clocks = [(c, stem(c, {"time", "hour", "hr", "clock"})) for c in df.columns]
    pairs = [(d, k) for d, a in dates for k, b in clocks if a is not None and b is not None and a == b and d != k]
    if len(pairs) != 1:
        return df
    (c, k), = pairs
    day, clock = df[c].str.strip(), df[k].str.strip()
    have = clock[clock != ""]
    hours = "hour" in name_tokens(k) or "hr" in name_tokens(k)
    if not len(have):
        return df
    if hours and have.str.fullmatch(r"\d{1,2}(?:\.0)?").all() and have.astype(float).max() <= 23:
        clock = clock.map(lambda v: f"{int(float(v)):02d}:00" if v else "")
    elif not have.str.fullmatch(CLOCK).all() or have.str.split(":").str[0].astype(int).max() > 23:   # 25:10 is a duration
        return df
    dp = parse_dates([u for u in dict.fromkeys(day) if u], c, args.dayfirst)
    read = {u: v for u, v in dp.values.items() if v is not None}
    if not read or len(read) < 0.9 * len(dp.values) or any(v.hour or v.minute for v in read.values()) or any(":" in u for u in read):
        return df
    both = [f"{read[a]:%Y-%m-%d} {b}" if a in read and b else (f"{read[a]:%Y-%m-%d}" if a in read else a) for a, b in zip(day, clock)]
    info["notes"].append({"action": "joined_date_and_time", "column": c, "count": len(both), "examples": [f"`{c}` and `{k}` were joined into `{c}`"]})
    info["limits"] += [f"`{c}`: {a}; use --dayfirst if it is wrong" for a in dp.assumptions] + [f"`{c}`: {a}" for a in dp.disclosures]
    alone = sum(a in read and not b for a, b in zip(day, clock))
    if alone:
        info["limits"].append(f"{alone} row(s) have a date but no `{k}`, so they count as midnight")
    out = df.copy()
    out[c] = both
    info["typed"] -= {c, k}
    return out.drop(columns=k)


def standardize(df, args, info):
    """Bring the table to one row per observation. The source is never changed, no value is invented, and each step is logged."""
    df = fy_years(df, info)
    if args.as_is:
        return df
    info["typed"] = set(info["typed"])
    df = join_date_and_clock(df, args, info)
    out = expand_lists(df, info)
    return measures_to_columns(out if out is not df else periods_to_rows(df, args, info), info)


def extract(args, headers, params):
    """Returns (DataFrame of strings, meta, info) where info carries notes, limits, typed columns and the delimiter."""
    src = args.source
    meta = {"format": "", "encoding": "", "pages": 1, "records_path": None, "other_candidates": [],
            "possibly_incomplete": False, "reason": None, "reported_total": None, "requested_subset": [], "sheet": None}
    info = {"notes": [], "limits": [], "typed": set(), "delimiter": None}
    if re.match(r"https?://", src, re.I):
        df, reasons = fetch_pages(args, headers, params, meta, info)
    else:
        df, reasons = fetch_file(args, os.path.splitext(src)[1].lower(), meta, info)
    if len(df) == 0 or len(df.columns) == 0:
        raise EtlError("extract", "no data rows were found", "Supply a source that contains rows.", 4)
    if meta["requested_subset"]:
        lim = next((v for k, v in urllib.parse.parse_qsl(urllib.parse.urlsplit(src).query) + list(params.items())
                    if k.lstrip("$").lower() in ("limit", "per_page", "perpage", "page_size", "pagesize", "top")), None)
        if reasons:
            reasons.append("the request itself set " + ", ".join(meta["requested_subset"]))
        elif lim is not None and str(lim).isdigit() and int(lim) == len(df):
            info["limits"].append(f"{len(df)} records were returned, which equals the requested limit; more may exist")
    if reasons:
        meta["possibly_incomplete"], meta["reason"] = True, "; ".join(dict.fromkeys(reasons))
    return df, meta, info


# ---------------------------------------------------------------- identifiers and sensitive columns (R6)
ID_LAST = {"id", "uuid", "guid", "key", "code"}
ID_ANY = {"zip", "postal", "phone", "sku", "zipcode", "postcode", "postalcode"}
LABEL_SUFFIX = {"number", "no", "num", "nbr", "nr"}      # label only after another word: Invoice Number
LABEL_LAST = {"account", "acct", "invoice", "store", "register", "branch", "terminal", "shop", "warehouse"}
GROUP_LAST = {"dept", "department", "region", "district", "zone", "site", "location", "machine", "sensor", "device", "team", "route",
              "cluster", "segment", "category", "class", "group", "line", "station", "plant", "ward", "territory"}
MEASURE_WORDS = {"count", "total", "sum", "avg", "average", "mean", "median", "sales", "revenue", "amount", "cost", "price", "value",
                 "balance", "per", "of", "qty", "quantity", "units", "rate", "score"}
QUALIFIERS = {"number", "no", "num", "home", "work", "office", "mobile", "cell", "primary", "secondary", "contact", "customer",
              "user", "client", "store", "product", "item", "street", "billing", "shipping", "ext", "extension", "prefix",
              "area", "from", "to", "origin", "destination", "start", "end", "old", "new", "plus"}
SENS_PREFIXES = ("email", "ssn", "phone", "address", "dob")
BIRTH_SINGLE = {"birthdate", "birthday", "birthyear", "birthplace"}
ORDINAL_WORDS = {"week", "wk", "day", "month", "quarter", "period", "hour", "year"}
TIME_YEAR_QUAL = {"fiscal", "financial", "calendar", "reporting", "report", "tax", "academic", "school", "budget"}


def is_qualifier(tok):
    return tok in QUALIFIERS or tok.isdigit()


def sensitive_hits(tokens):
    """Indexes of the name words that make a column personal data (email, phone, ssn, address, dob, first/last/full name, birth date...)."""
    hits = set()
    for i, t in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if t.startswith(SENS_PREFIXES) or t in BIRTH_SINGLE:
            hits.add(i)
        elif t == "e" and nxt == "mail":
            hits |= {i, i + 1}
        elif t in ("first", "last", "full") and nxt == "name":
            hits |= {i, i + 1}
        elif t == "birth" and nxt in ("date", "day", "year", "place"):
            hits |= {i, i + 1}
        elif t == "date" and nxt == "of" and tokens[i + 2:i + 3] == ["birth"]:
            hits |= {i, i + 1, i + 2}
    return hits


def short_numbers(values):
    """True when every value is a number of at most 6 digits before any decimal (placeholders and missing ignored)."""
    vals = [v for v in values if v.strip().lower() not in MISSING and v.strip().lower() not in PLACEHOLDER_WORDS]
    return bool(vals) and all(re.fullmatch(r"-?\d{1,6}(?:[.,]\d+)?", v.strip()) for v in vals)


def is_sensitive(name, col):
    """Personal data by content (mostly '@') or by name. A name match is lifted only when the name also has a word that
    is not a qualifier and every value is a short number (emails_sent, phone_calls). When in doubt the column stays protected."""
    if col.str.contains("@", regex=False).mean() > 0.5:
        return True
    tokens = name_tokens(name)
    hits = sensitive_hits(tokens)
    if not hits:
        return False
    others = [t for i, t in enumerate(tokens) if i not in hits]
    if any(not is_qualifier(t) for t in others) and short_numbers(list(col)):
        return False
    return True


def share_parsing_as_numbers(values):
    vals = [v for v in values if v.strip().lower() not in MISSING]
    if not vals:
        return 0.0
    uniq = list(dict.fromkeys(vals))
    res = parse_numbers(uniq)
    good = {u for u in uniq if res.values.get(u) is not None}
    return sum(v in good for v in vals) / len(vals)


def is_name_id(name, col=None):
    """Identifier by name. Returns True/False; `id_code_like` below handles the disclosed short-code case."""
    t = name_tokens(name)
    if not t:
        return False
    if t[-1] in ID_LAST:
        if col is not None:
            vals = [v for v in col if v.strip().lower() not in MISSING]
            if vals and sum(bool(re.fullmatch(r"-?\d+\.\d+", v.strip())) for v in vals) >= 0.9 * len(vals):
                return False
        return True
    if any(x in ID_ANY for x in t):
        others = [x for x in t if x not in ID_ANY]
        if all(is_qualifier(x) for x in others) or col is None:
            return True
        vals = [v for v in col if v.strip().lower() not in MISSING]
        if vals and not any(re.fullmatch(r"-?0\d+", v.strip()) for v in vals) and share_parsing_as_numbers(vals) >= 0.9:
            whole = [v.strip() for v in vals if re.fullmatch(r"\d+", v.strip())]
            if len(whole) == len(vals) and len({len(v) for v in whole}) == 1 and len(whole[0]) >= 5:
                return True
            return False
        return True
    return False


def groupable(vals):
    """2 to 20 distinct labels, each on 8 or more rows."""
    n = pd.Series(vals).value_counts()
    return 2 <= len(n) <= 20 and n.min() >= 8


def is_label(name, vals):
    """Whole numbers that name something (Store 3, Invoice Number) and so must never be summed, trended or scored."""
    t = name_tokens(name)
    if not t or not len(vals) or set(t[:-1]) & MEASURE_WORDS or not vals.str.fullmatch(r"\d+").all():
        return False
    if t[-1] in LABEL_LAST - {"account", "acct", "invoice"} and len(vals) >= 20 and 0.3 * len(vals) <= vals.nunique() < len(vals):
        return False   # `store` holding store sales: far too many different values for a label, yet some repeat
    return (t[-1] in LABEL_SUFFIX and len(t) > 1) or t[-1] in LABEL_LAST or (t[-1] in GROUP_LAST and groupable(vals))


def is_code_like_measure_name(name):
    t = name_tokens(name)
    return any(x in ID_ANY for x in t) and not all(is_qualifier(x) for x in t if x not in ID_ANY) and t[-1] not in ID_LAST


def time_year_name(name):
    t = name_tokens(name)
    return t == ["year"] or t == ["fy"] or (len(t) >= 2 and t[-1] == "year" and t[-2] in TIME_YEAR_QUAL)


def is_fiscal_name(name):
    return any(x in ("fiscal", "financial", "fy") for x in name_tokens(name))


def other_year_name(name):
    t = name_tokens(name)
    return bool(t) and t[-1] == "year" and not time_year_name(name)


def python_int_series(col):
    return [int(v) for v in col]


# ---------------------------------------------------------------- clean
TOTAL_EXACT = {"total", "totals", "grand total", "grand totals", "subtotal", "subtotals", "overall total", "sum"}
ALL_WORD = re.compile(r"(?:all|overall|combined|everyone|everything|entire)\b", re.I)
TOTAL_WORD = re.compile(r"\b(total|subtotal|sum|average|avg|mean)\b", re.I)
SENTINELS = [-999, -9999, -99999]
TIME_OF_DAY_RE = re.compile(r"\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AaPp]\.?[Mm]\.?)?")


class Axis:
    """What orders the rows in time: a date column, a year(+month...) combination, or an ordinal column."""

    def __init__(self, name, kind, cols, ts=None, num=None, labels=None, period=None):
        self.name, self.kind, self.cols = name, kind, set(cols)
        self.ts, self.num, self.labels, self.period = ts, num, labels, period


class ColResult:
    def __init__(self, role):
        self.role, self.series, self.unit = role, None, None
        self.logs, self.limits, self.quality = [], [], []
        self.zone, self.needs_context, self.mark, self.proof = None, False, None, False


def accept_column(ok, nm):
    """A column is read as numbers/dates when 90% parse, or 50% parse and the rest are at most 3 words without digits."""
    share = float(ok.mean())
    if share >= 0.9:
        return True, []
    if share >= 0.5:
        bad = list(nm[~ok].unique())
        if len(bad) <= 3 and not any(re.search(r"\d", b) for b in bad):
            return True, bad
    return False, []


REGION_WORDS = {"emea", "apac", "latam", "amer", "amers", "eu", "eur", "mea", "anz", "asean", "uk", "us", "usa", "sa", "row", "nam", "europe",
                "asia", "africa", "oceania", "asia pacific", "latin america", "south america", "middle east", "australia"}


def na_is_code(others):
    """True when a column's other values are regions or two-letter codes, so NA means North America, Namibia and so on."""
    u = {str(x) for x in others.unique()}
    if len(u) < 2:
        return False
    regions = sum(x.lower() in REGION_WORDS for x in u)
    return regions >= 0.5 * len(u) or (len(u) >= 3 and all(re.fullmatch(r"[A-Z]{2}", x) for x in u) and not u <= {"NO", "OK"})


NOTE_RE = re.compile(r"(?:sources?|notes?|footnotes?|disclaimer|remarks?|comments?|legend)\s*[:\-]|(?:generated|exported|printed|last updated|as of|downloaded|"
                     r"copyright|prepared|confidential|preliminary|internal use)\b.|\u00a9|\*+\s*\w|\(\w\)\s|\[\w\]\s|page \d|\d+ rows?\b", re.I)


def is_note(text):
    """Text that belongs under a table: `Source: ...`, `* estimated`, `Page 1 of 3`, or a whole sentence. A name such as Source One is data."""
    return bool(NOTE_RE.match(text.strip())) or len(text.split()) >= 7


def has_number(cells):
    """True when a cell after the first holds a plain number (not a date): such a line is a table row, not a note."""
    return any(loose_float(c) is not None and not re.search(r"\d[/.\-]\d{1,2}[/.\-]\d", str(c)) for c in cells if str(c).strip())


def notes_from(texts):
    """texts: the last full row's first cell, then the single-cell lines under it. How many of those lines are data: all lines
    after the first note, or after a total row, are notes."""
    if re.match(r"(?:grand |sub)?totals?\b", texts[0].strip(), re.I):
        return 0
    return next((k for k, x in enumerate(texts[1:]) if is_note(x)), len(texts) - 1)


class Cleaner:
    def __init__(self, df, args, info):
        self.df, self.args, self.info = df.copy(), args, info
        self.rows_raw = info.get("rows_raw", len(df))
        self.rown = info.get("rown", np.arange(1, len(df) + 1))
        self.log, self.quality, self.limits = [], [], []
        self.typed = set(info.get("typed", ()))
        self.sens, self.id_cols = [], set()
        self.cl, self.roles, self.cols = {}, {}, []
        self.date_zones, self.unread, self.unread_num = {}, {}, set()
        self.axis, self.calendar_cols = None, set()
        self.numeric_ids = []

    # -- logging helpers
    def note(self, action, column, count, ex=()):
        if count:
            self.log.append({"action": action, "column": column, "count": int(count), "examples": [str(e) for e in list(ex)[:5]]})

    def mask(self, col, vals):
        return ["***"] * len(list(vals)) if col in self.sens else list(vals)

    def lim(self, col, text):
        self.limits.append(f"`{col}`: {text}")

    # -- steps
    def run(self):
        self.mark_sensitive()
        self.trim_and_missing()
        self.remove_blank_rows()
        self.remove_footnotes()
        self.remove_repeated_headers()
        self.remove_totals()
        self.find_identifiers()
        self.handle_duplicates()
        self.text = self.df.copy()
        self.detect_columns()
        self.resolve_axis()
        self.drop_stray_dates()
        self.panel_labels()
        self.describe_columns()
        return self

    def mark_sensitive(self):
        self.sens = [c for c in self.df.columns if is_sensitive(c, self.df[c].str.strip())]

    def trim_and_missing(self):
        df = self.df
        for c in df.columns:
            t = df[c].str.strip()
            self.note("trim_whitespace", c, (t != df[c]).sum())
            df[c] = t
            miss = t.str.lower().isin(MISSING)
            na = t == "NA"
            if na.any():
                others = t[~miss]
                if na_is_code(others):
                    miss &= ~na
                    self.lim(c, f"`NA` ({int(na.sum())} rows) was kept as a label, like the other codes in the column, not read as missing")
                elif na.sum() > 0.05 * len(t) and others.nunique() <= 50 and not others.str.contains(r"\d", regex=True).any():
                    self.lim(c, f"`NA` ({int(na.sum())} rows) was read as missing; if it is a label such as North America, write it out and rerun")
            tok = miss & (t != "")
            self.note("missing_tokens_to_empty", c, tok.sum(), self.mask(c, t[tok].unique()))
            df[c] = t.where(~miss, "")

    def remove_blank_rows(self):
        blank = (self.df == "").all(axis=1).to_numpy()
        if blank.any() and not blank.all():
            self.note("removed_blank_rows", None, int(blank.sum()), [f"row {r}" for r in self.rown[blank][:5]])
            self.df, self.rown = self.df[~blank].reset_index(drop=True), self.rown[~blank]

    def remove_footnotes(self):
        """Text lines under the table (Source: ..., Note: ...) fill only the first cell."""
        df = self.df
        if len(df.columns) < 2 or len(df) < 4:
            return
        filled = (df != "").sum(axis=1).to_numpy()
        end = len(df)
        while end > 3 and df.iloc[end - 1, 0] and not has_number(df.iloc[end - 1, 1:]) and (filled[end - 1] == 1 or (NOTE_RE.match(df.iloc[end - 1, 0].strip()) and filled[end - 1] <= len(df.columns) / 2)):
            end -= 1
        end += notes_from(list(df.iloc[end - 1:, 0]))
        if end < len(df) and (filled[:end] > 1).mean() >= 0.9:
            texts = [clip(x, 60) for x in df.iloc[end:, 0]]
            self.note("removed_notes_under_table", None, len(texts), texts[:5])
            self.limits.append("text under the table was not counted as data: " + ", ".join(f"`{x}`" for x in texts[:3]))
            self.df, self.rown = df.iloc[:end].reset_index(drop=True), self.rown[:end]

    def remove_repeated_headers(self):
        """Files joined end to end repeat their header line in the middle."""
        if len(self.df.columns) < 2:
            return
        same = np.logical_and.reduce([(self.df[c] == str(c).strip()).to_numpy() for c in self.df.columns])
        if same.any() and not same.all():
            self.note("removed_repeated_header", None, int(same.sum()), [f"row {r}" for r in self.rown[same][:5]])
            self.df, self.rown = self.df[~same].reset_index(drop=True), self.rown[~same]

    # R3: total rows
    def remove_totals(self):
        df = self.df
        n = len(df)
        if n < 2:
            return
        cells = df.to_numpy()
        first = [next((v for v in row if v != ""), "") for row in cells]
        alive = list(range(n))
        while len(alive) > 1 and first[alive[-1]].strip().rstrip(":").strip().lower() in TOTAL_EXACT:
            self.drop_total(alive.pop())
        label = [next((v for v in row if v.strip() and TOTAL_WORD.search(v) and loose_float(v) is None), first[k]) for k, row in enumerate(cells)]
        exact = {i for i in alive if any(v.strip().rstrip(":").strip().lower() in TOTAL_EXACT for v in cells[i])}
        quiet = {i for i in alive if i not in exact and any(re.fullmatch(r"(?:all|overall|combined)(?: \w+)?|\w+ (?:combined|overall)", v.strip(), re.I) for v in cells[i])}
        labelled = {i for i in alive if TOTAL_WORD.search(first[i])} | exact | quiet
        top = alive[0] if len(alive) > 3 and any(loose_float(v) is None and (TOTAL_WORD.search(v) or ALL_WORD.match(v.strip())) for v in cells[alive[0]] if v.strip()) else None
        maybe = {i for i in alive if i != top and (TOTAL_WORD.search(first[i]) or i in exact or i in quiet)}
        if top is not None and any(self.total_row_confirmed(top, rows, set(), cells, {}, below=True)   # lookalike rows (Combined Arms) may be data
                                   for rows in ([j for j in alive if j not in maybe], alive)):
            alive.remove(top)
            self.drop_total(top)
            labelled.discard(top)
            top = None
        sums_only = {i for i in alive if ALL_WORD.match(first[i].strip()) and i not in labelled}
        last = alive[-1] if len(alive) > 3 else None
        if last is not None and last not in labelled | sums_only and sum(loose_float(v) is not None for v in cells[last]) >= 2:
            sums_only.add(last)
        blank_last = alive[-1] if (cells[alive[-1]][0] == "" and not any(cells[i][0] == "" for i in alive[:-1])) else None
        words = [sum(1 for v in cells[i] if v.strip() and loose_float(v) is None) for i in alive]
        typical = statistics.median(words) if words else 0
        blanks = [i for i, w in zip(alive, words) if (cells[i][0] == "" or w < typical) and any(loose_float(v) is not None for v in cells[i])
                  and not any(TOTAL_WORD.search(v) or ALL_WORD.match(v.strip()) for v in cells[i] if loose_float(v) is None)]
        if blanks and len(blanks) <= max(1, 0.2 * len(alive)):   # unlabelled subtotal rows (Excel pivots): exact sums only
            sums_only |= set(blanks) - labelled
        empties = [sum(v == "" for v in cells[i]) for i in alive]
        gap = statistics.median(empties) if empties else 0
        labelled |= {i for i, e in zip(alive, empties) if e > gap and TOTAL_WORD.search(label[i]) and i not in quiet}   # `East Subtotal` in the last column
        self.strong = exact | set(blanks) | quiet   # rows that are totals if their sums match: they mark where a group starts
        self.quiet_rows = quiet
        cands = sorted(labelled | sums_only | ({blank_last} if blank_last is not None else set()), reverse=True)
        cache, unsure = {}, []
        for i in cands:
            if i in alive and self.total_row_confirmed(i, alive, set(cands), cells, cache, sums=i in sums_only):
                alive.remove(i)
                self.drop_total(i)
            elif i in alive:
                unsure.append(i)
        for i in unsure:   # second pass: a grand total matches once the subtotals above it are gone; rows that failed are data
            if self.total_row_confirmed(i, alive, (set(cands) - set(unsure)) | {i}, cells, cache, sums=i in sums_only):
                alive.remove(i)
                self.drop_total(i)
            elif i in labelled and i not in quiet and (self.looks_aggregate(i, alive, cells) or re.search(r"\b(?:average|avg|mean)\b", label[i], re.I)):
                self.limits.append(f"row {self.rown[i]} (`{clip(label[i], 40)}`) looks like a total row, but its numbers do not match "
                                   "the sums or means of the rows above, so it was kept")
        if top in alive and self.total_row_confirmed(top, alive, set(), cells, {}, below=True):   # a top total over subtotals, now removed
            alive.remove(top)
            self.drop_total(top)
        self.removed_total_rows = n - len(alive)
        if len(alive) != n:
            keep = np.array(alive)
            self.df, self.rown = df.iloc[keep].reset_index(drop=True), self.rown[keep]

    def looks_aggregate(self, i, alive, cells):
        """A row that only says Total in its name (Total Wellness) is data; warn only when its numbers are bigger than every other row's."""
        cols = [k for k, v in enumerate(cells[i]) if loose_float(v) is not None]
        others = [j for j in alive if j != i]
        return bool(cols) and all(loose_float(cells[i][k]) > max((loose_float(cells[j][k]) or float("-inf")) for j in others) for k in cols)

    def drop_total(self, i):
        self.note("removed_total_row", None, 1, [f"row {self.rown[i]}"])

    def total_row_confirmed(self, i, alive, cand_set, cells, cache, sums=False, below=False):
        def col_vals(k):
            if k not in cache:
                cache[k] = [loose_float(v) for v in cells[:, k]]
            return cache[k]

        mine = {k: loose_float(v) for k, v in enumerate(cells[i]) if v != "" and loose_float(v) is not None}
        above = [j for j in alive if (j > i if below else j < i)]
        if below:
            return len(mine) >= 1 and len(above) >= 2 and all(self.matches(v, [col_vals(k)[j] for j in above], "sum") for k, v in mine.items())
        if not mine or len(above) < 2:
            return False
        prev = max([j for j in alive if j < i and j in cand_set], default=-1)
        strong = getattr(self, "strong", set())
        start = max([j for j in alive if j < i and j in strong], default=-1)
        own = [j for j in above if j > start and j not in strong]   # its group: rows since the last total-like row
        hard = cand_set - getattr(self, "quiet_rows", set())   # total-worded rows; `Combined Arms` may be data inside a group
        p2 = max([j for j in alive if j < i and j in hard], default=-1)
        variants = [above, [j for j in above if j > prev], [j for j in above if j not in cand_set], own, [j for j in above if j not in strong],
                    [j for j in above if j > p2 and j not in hard]]
        runs = []   # pivot layout: the unbroken run of rows just above that share one group value (West, West, ... West)
        if above and above[-1] == i - 1:
            for k, v in enumerate(cells[i - 1]):
                if v.strip() and loose_float(v) is None and k not in mine:
                    run = []
                    for j in reversed(above):
                        if cells[j][k] != v or j in cand_set and j not in getattr(self, "quiet_rows", set()):
                            break
                        run.append(j)
                    if 2 <= len(run) < len(above):
                        runs.append(run)
        variants += runs
        if sums and i in strong:   # unlabelled or `All ...` subtotal: its own group, or everything above that is not itself a subtotal
            variants = [above, own, [j for j in above if j not in strong]] + runs
        elif sums:   # no total word: only an exact match of every column's sum over all rows above counts
            variants = [above]
            if len(mine) < 2 and not ALL_WORD.match(cells[i][0].strip()):
                return False
        for rows in variants:
            if len(rows) < 2:
                continue
            avg = bool(re.search(r"\b(?:average|avg|mean)\b", " ".join(cells[i]), re.I))
            for mode in ("mean",) if avg and not sums else ("sum",):   # a match to the mean is too easy for ordinary rows
                if all(self.matches(v, [col_vals(k)[j] for j in rows], mode, cells[i][k]) for k, v in mine.items()):
                    return True
        return False

    @staticmethod
    def matches(v, vals, mode, shown=""):
        vals = [x for x in vals if x is not None]
        if not vals:
            return False
        exp = sum(vals) if mode == "sum" else sum(vals) / len(vals)
        m = re.search(r"[.,](\d+)\D*$", str(shown)) if mode == "mean" else None
        rounding = 0.5 * 10 ** -len(m.group(1)) if m else 0.0   # an average shown as 3.9 may be 3.875
        return abs(v - exp) <= 0.005 * abs(exp) + rounding + 1e-9

    # R6: identifiers
    def find_identifiers(self):
        df = self.df
        labels = []
        for c in df.columns:
            col = df[c]
            vals = col[col != ""]
            if is_name_id(c, vals):
                self.id_cols.add(c)
                if is_code_like_measure_name(c) and len(vals) and vals.str.fullmatch(r"\d{5,}").all() and vals.str.len().nunique() == 1:
                    self.lim(c, "looks like a measure by its name but its values are whole numbers of the same length, like codes, "
                                "so it was treated as an identifier and not analyzed")
                continue
            if self.leading_zero_id(c, vals) or self.long_digit_id(c, vals):
                self.id_cols.add(c)
            elif is_label(c, vals):
                self.id_cols.add(c)
                labels.append(c)
        if labels:
            self.limits.append(f"{join_names(labels)}: whole numbers read as labels because of the name, not as amounts; "
                               "rename the column if it is a measure")
        c0 = df.columns[0]
        v0 = df[c0]
        if c0 not in self.id_cols and len(df) > 1 and v0.str.fullmatch(r"\d+").all() and v0.nunique() == len(v0) \
                and not (time_year_name(c0) or name_tokens(c0)[-1:] and name_tokens(c0)[-1] in ORDINAL_WORDS):
            ints = python_int_series(v0)
            if all(b - a == 1 for a, b in zip(ints, ints[1:])) and not self.reads_as_dates(c0, v0):
                self.id_cols.add(c0)
                if 36526 <= ints[0] and ints[-1] <= 54788 and len(ints) >= 8 and name_tokens(c0)[-1:] != ["id"]:
                    self.lim(c0, "was read as an identifier, but its values could also be Excel date numbers; if so, name the column `date` and rerun")

    def reads_as_dates(self, c, col):
        uniq = list(col[col != ""].unique())
        dp = parse_dates(uniq, c, self.args.dayfirst, list(col[col != ""]))
        return bool(uniq) and sum(v is not None for v in dp.values.values()) >= 0.9 * len(uniq)

    @staticmethod
    def leading_zero_id(c, vals):
        if not any(re.fullmatch(r"0\d+", v) for v in vals.unique()):
            return False
        toks = name_tokens(c)
        padded_part = toks and toks[-1] in ORDINAL_WORDS and vals.str.fullmatch(r"\d{1,2}").all()
        return not padded_part

    @staticmethod
    def long_digit_id(c, vals):
        if not len(vals) or not vals.str.fullmatch(r"\d+").all() or vals.str.len().max() < 15:
            return False
        return parse_dates(list(vals.unique()), c).inferred != "epoch"

    # R3: duplicates
    def handle_duplicates(self):
        df = self.df
        dups = df.duplicated(keep="first").to_numpy()
        if not dups.any():
            return
        count, rows = int(dups.sum()), [int(r) for r in self.rown[dups]]
        deduped = df[~dups]
        keys = [c for c in df.columns if name_tokens(c)[-1:] and name_tokens(c)[-1] in ID_LAST
                and (deduped[c] != "").all() and deduped[c].is_unique]
        if keys and count <= 0.1 * len(df):
            self.note("removed_duplicate_rows", None, count, [f"row {r}" for r in rows])
            self.limits.append(f"{count} exact duplicate row(s) were removed (source rows {', '.join(map(str, rows[:10]))}"
                               f"{', ...' if count > 10 else ''}) because `{keys[0]}` is unique otherwise")
            self.df, self.rown = df[~dups].reset_index(drop=True), self.rown[~dups]
        else:
            self.quality.append({"type": "duplicate_rows_kept", "count": count, "examples": [f"row {r}" for r in rows[:5]]})
            if self.info.get("expanded"):
                self.limits.append(f"{count} identical list entries were kept (in records {', '.join(map(str, rows[:10]))}); repeats inside one record are usually real")
                return
            self.limits.append(f"{count} duplicate row(s) were kept (source rows {', '.join(map(str, rows[:10]))}"
                               f"{', ...' if count > 10 else ''}); they may be real repeats and count in every total")

    # types
    def detect_columns(self):
        names = list(self.df.columns)
        results = {c: self.detect_one(c, None) for c in names}
        marks = [r.mark for r in results.values() if r.proof and r.role == "number"]
        for c in names:
            if results[c].needs_context:
                results[c] = self.detect_one(c, marks)
        for c in names:
            self.commit(c, results[c])

    def num_ctx(self, other_marks):
        d = self.args.decimal
        return {"decimal": {"comma": ",", "dot": "."}.get(d), "semicolon": self.info.get("delimiter") == "semicolon",
                "other_marks": other_marks}

    def detect_one(self, c, other_marks):
        s = self.df[c]
        nm = s[s != ""]
        if c in self.id_cols:
            r = ColResult("identifier")
            r.series = s
            return r
        r = ColResult("category")
        uniq = list(nm.unique())
        if len(nm):
            if self.try_date(c, s, nm, uniq, r) or self.try_number(c, s, nm, uniq, r, other_marks):
                return r
        r.role = "category" if (len(nm) and nm.nunique() <= 50 and nm.nunique() <= len(s) / 2) else "text"
        r.series = s
        return r

    def try_date(self, c, s, nm, uniq, r):
        dp = parse_dates(uniq, c, self.args.dayfirst, list(nm))
        ok = nm.map(lambda x: dp.values.get(x) is not None)
        acc, ph = accept_column(ok, nm)
        if dp.unread:
            r.limits.append(f"`{c}`: {dp.unread}")
            self.unread[c] = dp.unread
        if not acc:
            return False
        r.role = "date"
        zs = {dp.zones[x] for x in nm[ok]}
        r.zone = "mixed" if len(zs) > 1 else (next(iter(zs)) if zs else None)
        series = pd.to_datetime(pd.Series([dp.values.get(x) if x else None for x in s]))
        series.index = s.index
        r.series = series
        bad = nm[~ok]
        self.unparsed(c, r, bad, ph, "dates", len(nm))
        for a in dp.assumptions:
            r.logs.append(("date_order_assumed", 1, [a]))
            r.limits.append(f"`{c}`: {a}; use --dayfirst if it is wrong")
        r.limits += [f"`{c}`: {d}" for d in dp.disclosures]
        if dp.month_year:
            r.logs.append(("month_year_labels", int(ok.sum()), [f"read as month and year ({dp.month_year})"]))
        if dp.fiscal:
            r.limits.append(f"`{c}`: fiscal quarters were placed on calendar quarters, so exact dates may be shifted although order and spacing are right")
        self.inferred_notes(c, r, dp)
        return True

    @staticmethod
    def inferred_notes(c, r, dp):
        if dp.inferred in ("epoch_unnamed", "excel_serial"):
            what = {"epoch_unnamed": "epoch seconds or milliseconds (whole minutes that rise or fall steadily)",
                    "excel_serial": "Excel serial day numbers"}[dp.inferred]
            r.limits.append(f"`{c}`: whole numbers were read as {what}; the name does not say it is a time, so check this reading")
        elif dp.inferred:
            r.logs.append(("date_format_inferred", 1, [dp.inferred]))

    def unparsed(self, c, r, bad, placeholders, kind, total):
        if len(bad) == 0:
            return
        if placeholders:
            n = int(self.df[c].isin(placeholders).sum())
            r.limits.append(f"`{c}`: {n} of {total} values ({n / total:.0%}) were not {kind} and were treated as missing: "
                            + ", ".join(f"`{clip(b, 20)}`" for b in self.mask(c, placeholders)))
            r.logs.append(("placeholders_to_missing", n, self.mask(c, placeholders)))
            return
        r.logs.append((f"unparsed_{kind}_to_missing", len(bad), self.mask(c, bad.unique())))
        r.limits.append(f"`{c}`: {len(bad)} of {total} values ({len(bad) / total:.1%}) could not be read as {kind} and were treated as missing, for example "
                        + ", ".join(f"`{clip(b, 20)}`" for b in self.mask(c, bad.unique())[:3]))
        bad_idx = self.df.index[self.df[c].isin(set(bad))]
        r.logs.append(("unparsed_rows", len(bad_idx), [f"row {self.rown[i]}" for i in bad_idx[:5]]))

    def try_number(self, c, s, nm, uniq, r, other_marks):
        if c in self.typed:
            r.role = "number"
            r.series = pd.to_numeric(s.where(s != "", np.nan), errors="coerce").astype(float)
            r.series = self.drop_sentinels(c, r, r.series)
            return True
        res = parse_numbers(uniq, self.num_ctx(other_marks))
        if res.mixed:
            r.quality.append({"type": "mixed_currency", "column": c, "count": len(nm)})
            r.limits.append(f"`{c}`: values use more than one currency, so the column was not read as numbers")
            self.unread[c] = "mixed currency"
            self.unread_num.add(c)
            return False
        if res.reason:
            r.limits.append(f"`{c}`: {res.reason}, so the column was left as text and not analyzed")
            self.unread[c] = res.reason
            self.unread_num.add(c)
            return False
        ok = nm.map(lambda x: res.values.get(x) is not None)
        acc, ph = accept_column(ok, nm)
        if not acc:
            return False
        r.role, r.unit, r.mark = "number", res.unit, res.mark
        r.proof = res.source in ("proof", "arg")
        r.needs_context = res.needs_context
        series = pd.Series([res.values.get(x) if x else np.nan for x in s], index=s.index, dtype=float)
        self.unparsed(c, r, nm[~ok], ph, "numbers", len(nm))
        r.series = self.drop_sentinels(c, r, series)
        if res.unit:
            r.logs.append(("unit_detected", 1, [res.unit]))
        r.limits += [f"`{c}`: {t}" for t in res.notes]
        if res.scaled:
            r.logs.append(("scale_letters_applied", int(ok.sum()), ["K, M, B multiplied out"]))
        if res.assumption:
            a = res.assumption
            alt = "decimal comma" if a["mark"] == "." else "dot or comma grouping"
            text = (f"`{a['example']}` was read as {a['read']:g}, not {a['alt']:g} (assumed "
                    f"{'dot' if a['mark'] == ',' else 'comma'} grouping and decimal {'comma' if a['mark'] == ',' else 'dot'}); "
                    f"use --decimal {'dot' if a['mark'] == ',' else 'comma'} if wrong")
            r.logs.append(("number_format_assumed", 1, [text]))
            r.limits.append(f"`{c}`: {text}")
        return True

    def drop_sentinels(self, c, r, series):
        vals = series.dropna()
        sent = vals.isin(SENTINELS)
        if sent.any() and (vals[~sent] >= 0).all():
            r.logs.append(("sentinel_to_missing", int(sent.sum()), list(vals[sent].unique())))
            series = series.where(~series.isin(SENTINELS), np.nan)
        return series

    def commit(self, c, r):
        for a, n, ex in r.logs:
            self.note(a, c, n, ex)
        self.limits += r.limits
        self.quality += r.quality
        self.cl[c], self.roles[c] = r.series, r.role
        if r.role == "date":
            if r.zone == "unspecified" and re.search(r"\b(?:utc|gmt|zulu)\b", c, re.I):
                r.zone = "UTC"   # Created (UTC): the name states the zone
            self.date_zones[c] = r.zone
        s = r.series
        miss = int(s.isna().sum()) if r.role in ("number", "date") else int((s == "").sum())
        distinct = int(s.nunique()) if r.role in ("number", "date") else int(s[s != ""].nunique())
        self.cols.append({"name": c, "role": r.role, "missing": miss, "distinct": distinct, "unit": r.unit, "stats": {}})
        if r.role == "identifier" and c not in self.id_cols:
            self.id_cols.add(c)

    # R2: what orders the rows
    def resolve_axis(self):
        dates = [c for c in self.cl if self.roles[c] == "date"]
        datecols = [c for c in dates if c not in self.sens]
        self.private_dates = dates if dates and not datecols else []
        years = self.year_candidates()
        timey = [y for y in years if y[0] < 2]
        if datecols:
            t = min(datecols, key=lambda c: (int(self.cl[c].isna().sum()), datecols.index(c)))
            self.axis = Axis(t, "date", [t], ts=self.cl[t])
            if len(datecols) > 1:
                self.limits.append("other date columns not used as the time axis: " + ", ".join(f"`{c}`" for c in datecols if c != t))
            self.calendar_cols = {y[2] for y in timey}
        else:
            self.axis = self.parts_axis(timey) or self.year_axis(years) or self.ordinal_axis()
            if self.axis:
                self.calendar_cols = set(self.axis.cols) | {y[2] for y in timey}
        if self.axis and self.axis.kind == "ordinal":
            self.lim(self.axis.name, "orders the rows but is not a calendar date (the year is unknown), so periods are positions in that order")
        if self.axis and self.calendar_cols:
            self.note("calendar_parts_not_tested", None, len(self.calendar_cols), sorted(self.calendar_cols))
        self.time_of_day_note()

    def year_candidates(self):
        out = []
        for i, c in enumerate(self.cl):
            if self.roles[c] != "number" or c in self.sens or c in self.id_cols:
                continue
            v = self.cl[c].dropna()
            if not len(v) or not (v == v.round()).all() or not v.between(1900, 2100).all():
                continue
            if time_year_name(c):
                out.append((0 if name_tokens(c) == ["year"] else 1, i, c))
            elif other_year_name(c):
                out.append((2, i, c))
        return sorted(out)

    def year_axis(self, years):
        if not years:
            return None
        rank, _, c = years[0]
        if rank == 2 and not self.other_year_ok(c):
            return None
        self.cl[c] = pd.to_datetime(self.cl[c].map(lambda y: dt.datetime(int(y), 1, 1) if pd.notna(y) else None))
        self.roles[c] = "date"
        for d in self.cols:
            if d["name"] == c:
                d["role"] = "date"
        self.note("year_column_as_date", c, 1)
        if rank == 2:
            self.lim(c, "was used as the time axis because no other date or year column exists and every value is unique; check that it is a year of the data")
        if is_fiscal_name(c):
            self.lim(c, "fiscal years were placed on the calendar year, so exact dates may be shifted although order and spacing are right")
        return Axis(c, "date", [c], ts=self.cl[c])

    def other_year_ok(self, c):
        v = self.cl[c].dropna()
        return v.is_unique

    def parts_axis(self, timey):
        if not timey:
            return None
        ycol = timey[0][2]
        part = self.find_parts(ycol)
        if part is None:
            return None
        name, ts, cols = part
        self.note("time_axis_from_parts", name, int(ts.notna().sum()), cols)
        if is_fiscal_name(ycol):
            self.lim(ycol, "fiscal periods were placed on the calendar, so exact dates may be shifted although order and spacing are right")
        return Axis(name, "date", cols, ts=ts)

    def find_parts(self, ycol):
        by_word = {}
        for c in self.cl:
            toks = name_tokens(c)
            if c != ycol and c not in self.sens and c not in self.id_cols and toks and toks[-1] in ("month", "quarter", "week", "day"):
                by_word.setdefault(toks[-1], c)
        years = self.cl[ycol].round().astype("Int64")
        attempts = []
        if "month" in by_word:
            attempts += [("month", by_word["month"], by_word.get("day")), ("month", by_word["month"], None)]
        attempts += [(k, by_word[k], None) for k in ("week", "quarter") if k in by_word]
        for kind, main, day_col in attempts:
            ts = self.compose(years, kind, self.cl[main], self.cl[day_col] if day_col else None)
            if ts is not None:
                cols = [ycol, main] + ([day_col] if day_col else [])
                return " + ".join(cols), ts, cols
        return None

    @staticmethod
    def part_numbers(col, kind):
        """Month, quarter or week numbers of a column (numbers, month names, or Q1..Q4)."""
        out = []
        for v in col:
            n = None
            if isinstance(v, (int, float, np.number)) and pd.notna(v) and float(v) == int(v):
                n = int(v)
            elif isinstance(v, str) and v.strip():
                t = v.strip()
                if kind == "month" and MONTH_NAME_RE.fullmatch(t):
                    n = mon_number(t)
                elif kind == "quarter" and re.fullmatch(r"[Qq][1-4]", t):
                    n = int(t[1])
            out.append(n)
        return out

    def compose(self, years, kind, col, day_col):
        nums = self.part_numbers(list(col), kind)
        days = self.part_numbers(list(day_col), "day") if day_col is not None else [1] * len(nums)
        limit = {"month": 12, "quarter": 4, "week": 53}[kind]
        out, good = [], 0
        for y, n, d in zip(years, nums, days):
            v = pd.NaT
            if pd.notna(y) and n is not None and 1 <= n <= limit and d is not None:
                try:
                    if kind == "month":
                        v = pd.Timestamp(int(y), n, d)
                    elif kind == "quarter":
                        v = pd.Timestamp(int(y), 3 * (n - 1) + 1, 1)
                    else:
                        iso = dt.date.fromisocalendar(int(y), n, 1)
                        v = pd.Timestamp(iso.year, iso.month, iso.day)
                    good += 1
                except ValueError:
                    v = pd.NaT
            out.append(v)
        return pd.Series(pd.to_datetime(out), index=col.index) if good >= 0.9 * max(1, int(years.notna().sum())) else None

    def ordinal_axis(self):
        for c in self.cl:
            toks = name_tokens(c)
            if c in self.sens or c in self.id_cols:
                continue
            by_name = bool(toks) and toks[-1] in ORDINAL_WORDS
            if self.roles[c] == "number" and by_name:
                v = self.cl[c].dropna()
                if len(v) < 2 or not (v == v.round()).all():
                    continue
                if (np.diff(v.to_numpy()) >= 0).all():
                    num_arr = self.cl[c].to_numpy(float)
                    labels = [self.label_of(x) for x in num_arr]
                    return Axis(c, "ordinal", [c], num=num_arr, labels=labels, period=toks[-1])
                self.lim(c, "looks like an order column but its values go back down (for example months 1 to 12 repeated with no year "
                            "column), so it was not used as a time axis")
            elif self.roles[c] in ("category", "text"):
                ax = self.month_name_axis(c)
                if ax:
                    return ax
        return None

    @staticmethod
    def label_of(x):
        return "" if pd.isna(x) else str(int(x))

    def month_name_axis(self, c):
        s = self.cl[c]
        vals = [v for v in s if v != ""]
        if len(vals) < 2 or not all(MONTH_NAME_RE.fullmatch(v) for v in vals):
            return None
        nums = [mon_number(v) for v in vals]
        if len(set(nums)) != len(nums):
            return self.repeated_month_axis(c, s, nums)
        if sum(b < a for a, b in zip(nums, nums[1:])) > 1:
            return None
        arr, wrap, prev = [], 0, None
        for v in s:
            if v == "":
                arr.append(np.nan)
                continue
            m = mon_number(v)
            if prev is not None and m < prev:
                wrap += 12
            prev = m
            arr.append(m + wrap)
        return Axis(c, "ordinal", [c], num=np.array(arr, float), labels=list(s), period="month")

    def drop_stray_dates(self):
        """One or two dates years away from all the others (2204 for 2024) must not stretch the time axis."""
        if self.axis is None or self.axis.kind == "ordinal":
            return
        ts = self.axis.ts
        v = ts.dropna()
        if len(v) < 10:
            return
        lo, hi = v.quantile(0.1), v.quantile(0.9)
        span = max(hi - lo, pd.Timedelta(days=1))
        far = ((ts < lo - 5 * span) | (ts > hi + 5 * span)).to_numpy()
        far = far & ((ts < lo - pd.Timedelta(days=365)) | (ts > hi + pd.Timedelta(days=365))).to_numpy()
        same = ts[far].nunique() == 1   # one repeated placeholder such as 1900-01-01
        if 0 < far.sum() <= max(2, (0.2 if same else 0.02) * len(v)):
            where = ", ".join(f"row {self.rown[i]}: {ts.iloc[i]:%Y-%m-%d}" for i in np.where(far)[0][:5])
            self.limits.append(f"`{self.axis.name}`: {int(far.sum())} date(s) lie far outside the rest and look like typing errors or placeholders ({where}); "
                               "those rows were left out of the time analysis")
            self.axis.ts = ts.where(~far)

    def panel_labels(self):
        """A whole-number column whose same few values each appear equally often in every period is a label (one row per store and
        week), whatever its name is."""
        if self.axis is None:
            return
        when = pd.Series(self.axis.ts if self.axis.kind != "ordinal" else self.axis.num)
        found = []
        for c in [c for c in self.cl if self.roles[c] == "number" and c not in self.sens and c not in self.calendar_cols]:
            v = self.cl[c]
            if v.isna().any() or not (v == v.round()).all() or v.min() < 0 or not groupable(v) or set(name_tokens(c)) & MEASURE_WORDS:
                continue
            table = pd.crosstab(when.to_numpy(), v.to_numpy())
            if len(table) >= 8 and table.to_numpy().max() > 0 and (table == int(table.stack().mode()[0])).to_numpy().mean() >= 0.9 \
                    and int(table.stack().mode()[0]) > 0:
                self.cl[c], self.roles[c] = v.astype("int64").astype(str), "category"
                next(d for d in self.cols if d["name"] == c)["role"] = "category"
                found.append(c)
        if found:
            self.limits.append(f"{join_names(found)}: the same few whole numbers appear in every period, so they were read as group labels, not amounts")

    def repeated_month_axis(self, c, s, nums):
        """Month names that repeat because the table holds one block of months per group (region, product...)."""
        order = list(dict.fromkeys(nums))
        if len(order) < 3 or sum(b < a for a, b in zip(order, order[1:])) > 1:
            return None
        one_each = any(self.roles[g] in ("category", "text", "identifier") and g != c and self.cl[g].nunique() > 1
                       and not pd.DataFrame({"g": self.cl[g], "m": s})[s != ""].duplicated().any() for g in self.cl)
        if not one_each:
            return None
        start = next((b for a, b in zip(order, order[1:]) if b < a), None)
        pos = {m: m + (12 if start is not None and m < order[0] else 0) for m in order}
        return Axis(c, "ordinal", [c], num=np.array([pos[mon_number(v)] if v else np.nan for v in s], float), labels=list(s), period="month")

    def time_of_day_note(self):
        if not self.axis or self.axis.kind != "date" or self.axis.ts is None:
            return
        v = self.axis.ts.dropna()
        if not len(v) or not ((v.dt.hour == 0) & (v.dt.minute == 0)).all():
            return
        for c in self.cl:
            if self.roles[c] in ("category", "text"):
                col = self.cl[c]
                col = col[col != ""]
                if len(col) and col.str.fullmatch(TIME_OF_DAY_RE.pattern).mean() >= 0.9:
                    self.lim(c, f"holds clock times that were not combined with the date column `{self.axis.name}`, so time of day was not used")

    # statistics and quality
    def describe_columns(self):
        now = pd.Timestamp.now()
        n = len(self.df)
        for d in self.cols:
            c, role = d["name"], d["role"]
            s = self.cl[c]
            if c in self.sens:
                continue
            if role == "number":
                v = s.dropna()
                if len(v):
                    d["stats"] = {k: round(float(x), 6) for k, x in
                                  zip(["min", "p25", "median", "mean", "p75", "max", "sum"],
                                      [v.min(), v.quantile(.25), v.median(), v.mean(), v.quantile(.75), v.max(), v.sum()])}
            elif role == "category":
                d["stats"] = {"top": [[str(k), int(x)] for k, x in s[s != ""].value_counts().head(5).items()]}
            elif role == "date":
                self.describe_dates(d, s, now, c)
            if n and d["missing"] / n > 0.2:
                self.quality.append({"type": "mostly_missing", "column": c, "missing": d["missing"], "of": n})
            if d["distinct"] <= 1 and n > 1:
                self.quality.append({"type": "constant_column", "column": c})
            if role in ("category", "text"):
                self.label_variants(c, s)
        self.number_id_note()

    def describe_dates(self, d, s, now, c):
        v = s.dropna()
        if not len(v):
            return
        st = ts_style(v)
        d["stats"] = {"min": fmt_ts(v.min(), st), "max": fmt_ts(v.max(), st)}
        fut = v[v > now]
        if len(fut):
            self.quality.append({"type": "future_dates", "column": c, "count": int(len(fut))})
        if (v == pd.Timestamp("1970-01-01")).any():
            self.quality.append({"type": "epoch_zero_dates", "column": c, "count": int((v == pd.Timestamp("1970-01-01")).sum())})

    def label_variants(self, c, s):
        v = s[s != ""]
        norm = v.str.lower().str.replace(r"\s+", " ", regex=True)
        g = pd.DataFrame({"n": norm, "o": v}).groupby("n")["o"].nunique()
        variants = g[g > 1]
        if len(variants):
            self.quality.append({"type": "label_variants", "column": c, "examples": [str(x) for x in variants.index[:5]]})

    def number_id_note(self):
        ids = [c for c in self.cl if c in self.id_cols]
        numeric = [c for c in ids if (self.cl[c] != "").any() and self.cl[c][self.cl[c] != ""].str.fullmatch(r"-?\d+(?:\.\d+)?").all()]
        if numeric:
            self.note("identifier_numbers_not_measured", None, len(numeric), [str(x) for x in numeric])


# ---------------------------------------------------------------- analysis: periods, trends, groups (R7)
PERIODS = [("hour", 3600), ("day", 86400), ("week", 7 * 86400), ("month", 31 * 86400), ("quarter", 92 * 86400), ("year", 366 * 86400)]
EPOCH = pd.Timestamp("1970-01-01")
FREQ = {"hour": "h", "day": "D", "week": "W-SUN", "month": "M", "quarter": "Q", "year": "Y"}  # weeks start on Monday
ORDINAL_MAX_PERIODS = 400
MAX_GROUP_TESTS = 400
FINE_MAX = 20000      # days or hours that outliers are judged on one by one
INT_MIN = np.iinfo(np.int64).min


def fmt_ts(ts, style):
    return ts.strftime({"d": "%Y-%m-%d", "m": "%Y-%m-%d %H:%M", "s": "%Y-%m-%d %H:%M:%S"}[style])


def ts_style(series):
    s = series.dropna()
    if len(s) == 0 or ((s.dt.hour == 0) & (s.dt.minute == 0) & (s.dt.second == 0)).all():
        return "d"
    return "m" if (s.dt.second == 0).all() else "s"


def period_index(ts, per):
    """Integer period number of each timestamp."""
    return ts.dt.to_period(FREQ[per]).array.asi8


def period_start(i, per):
    return pd.Period(ordinal=int(i), freq=FREQ[per]).start_time


def theil_sen(x, y):
    i, j = np.triu_indices(len(x), 1)
    slope = float(np.median((y[j] - y[i]) / (x[j] - x[i])))
    return slope, float(np.median(y - slope * x))


def mann_kendall_p(y):
    n = len(y)
    i, j = np.triu_indices(n, 1)
    s = float(np.sign(y[j] - y[i]).sum())
    _, counts = np.unique(y, return_counts=True)
    var = n * (n - 1) * (2 * n + 5) / 18 - sum(t * (t - 1) * (2 * t + 5) for t in counts) / 18
    if var <= 0:
        return 1.0
    z = 0.0 if s == 0 else (s - math.copysign(1, s)) / math.sqrt(var)
    return math.erfc(abs(z) / math.sqrt(2))


def eta_sq(values, groups):
    v = np.asarray(values, float)
    tot = ((v - v.mean()) ** 2).sum()
    if tot == 0:
        return 0.0
    between = sum(len(v[groups == g]) * (v[groups == g].mean() - v.mean()) ** 2 for g in np.unique(groups))
    return float(between / tot)


def robust_scale(d):
    mad = float(np.median(np.abs(d - np.median(d)))) * 1.4826
    if mad > 0:
        return mad
    q1, q3 = np.percentile(d, [25, 75])
    return float((q3 - q1) / 1.349)


class PeriodCtx:
    """The analysis periods: an integer period number for every row, the excluded partial periods, and how to label them."""

    def __init__(self, kind, per, idx, valid, lo, hi, excl, frac, gap=None):
        self.kind, self.per, self.idx, self.valid = kind, per, idx, valid
        self.lo, self.hi, self.excl, self.frac, self.gap = lo, hi, excl, frac, gap

    def label(self, i):
        if self.kind == "ordinal":
            return str(int(i))
        return fmt_ts(period_start(i, self.per), "m" if self.per == "hour" else "d")

    def weekday(self, i):
        return period_start(i, self.per).weekday() if self.kind == "date" else None

    def season(self, i):
        """What a repeating pattern is keyed on: weekday for daily periods, month or quarter of the year for those."""
        if self.kind != "date" or self.per not in ("hour", "day", "month", "quarter"):
            return None
        s = period_start(i, self.per)
        return s.weekday() if self.per == "day" else s.hour if self.per == "hour" else s.month

    def x(self, idx):
        return (idx - self.lo).astype(float)


def build_period_ctx(axis, n, limits, unit=None):
    """Choose the analysis period. Returns a PeriodCtx, or None after adding a limits entry."""
    if axis.kind == "ordinal":
        return ordinal_ctx(axis, n, limits)
    ts = axis.ts
    valid = ts.notna().to_numpy()
    tv = ts[valid]
    secs = ((tv - EPOCH).dt.total_seconds()).to_numpy()
    u = np.unique(secs)
    if len(u) < 2:
        limits.append("fewer than 2 distinct timestamps, so trends were not tested")
        return None
    gap = float(np.median(np.diff(u)))
    chosen = None
    if unit:
        chosen = (unit, period_index(tv, unit))
    for per, ln in PERIODS if chosen is None else []:
        if ln >= gap:
            idx_all = period_index(tv, per)
            if idx_all.max() - idx_all.min() + 1 <= 120:
                chosen = (per, idx_all)
                break
    if chosen is None and gap > PERIODS[-1][1]:   # dates years apart (1990, 2000, 2010): count in years
        idx_all = period_index(tv, "year")
        if idx_all.max() - idx_all.min() + 1 <= 120:
            chosen = ("year", idx_all)
        else:
            limits.append(f"the dates span {int(idx_all.max() - idx_all.min() + 1)} years, more than the 120 periods trends are tested over, so trends were not tested")
            return None
    if chosen is None:
        limits.append("no period length gives 120 or fewer periods, so trends were not tested")
        return None
    per, idx_v = chosen
    idx = np.full(n, INT_MIN, dtype=np.int64)
    idx[valid] = idx_v
    lo, hi = int(idx_v.min()), int(idx_v.max())
    excl = set()
    lo_s, lo_e, hi_s, hi_e = [(period_start(p, per) - EPOCH).total_seconds() for p in (lo, lo + 1, hi, hi + 1)]
    for p, missing, length, which in ((hi, hi_e - (secs.max() + gap), hi_e - hi_s, "last"), (lo, (secs.min() - gap) - lo_s, lo_e - lo_s, "first")):
        if missing > 0.05 * length:
            excl.add(p)
    frac = np.zeros(n)
    starts = {p: (period_start(p, per) - EPOCH).total_seconds() for p in np.unique(idx_v)}
    lens = {p: (period_start(p + 1, per) - EPOCH).total_seconds() - starts[p] for p in starts}
    f = np.array([(s_ - starts[p]) / lens[p] for s_, p in zip(secs, idx_v)])
    frac[valid] = f - f.mean()
    return PeriodCtx("date", per, idx, valid, lo, hi, excl, frac, gap)


def ordinal_ctx(axis, n, limits):
    num = axis.num
    valid = ~np.isnan(num)
    if valid.sum() < 2:
        limits.append("fewer than 2 positions on the order column, so trends were not tested")
        return None
    idx = np.full(n, INT_MIN, dtype=np.int64)
    idx[valid] = num[valid].astype(np.int64)
    lo, hi = int(idx[valid].min()), int(idx[valid].max())
    if hi - lo + 1 > ORDINAL_MAX_PERIODS:
        limits.append(f"the order column `{axis.name}` spans {hi - lo + 1} positions (more than {ORDINAL_MAX_PERIODS}), so trends were not tested")
        return None
    return PeriodCtx("ordinal", axis.period, idx, valid, lo, hi, set(), np.zeros(n))


def trend_fit(ser, ctx):
    """Theil-Sen line and Mann-Kendall test for one series indexed by period number."""
    x = (ser.index.to_numpy() - ctx.lo).astype(float)
    y = ser.to_numpy(float)
    pick = np.linspace(0, len(y) - 1, 800).astype(int) if len(y) > 2500 else slice(None)   # pairwise tests on long series: evenly spaced sample
    slope, icpt = theil_sen(x[pick], y[pick])
    p = mann_kendall_p(y[pick])
    resid = y - (icpt + slope * x)
    ac = float(np.corrcoef(resid[:-1], resid[1:])[0, 1]) if np.std(resid[:-1]) > 0 and np.std(resid[1:]) > 0 else 0.0
    sf, ef = icpt + slope * x[0], icpt + slope * x[-1]
    big = abs(ef - sf) >= 0.1 * abs(float(np.median(y)))
    level, year = float(np.median(y)), {"day": 365, "week": 52, "month": 12, "quarter": 4}.get(ctx.per, 0)
    k = year if year and len(y) >= 1.95 * year else max(2, len(y) // 8)   # two years or more: compare whole years
    cyclic = ac > 0.5 and len(y) >= 16 and abs(float(np.mean(y[-k:]) - np.mean(y[:k]))) < 0.1 * abs(level)
    return {"cyclic": cyclic, "level": level, "slope": slope, "icpt": icpt, "p": p, "ac": ac, "sf": sf, "ef": ef, "big": big, "x": x, "y": y, "resid": resid, "n": len(ser),
            "weekday": None, "trend": False, "step": None, "local": None}


def find_step(y, fit):
    """(position, level before, level after) when two flat levels fit far better than the line and explain nearly all movement."""
    n = len(y)
    if n < 16:
        return None
    cs, cq = np.cumsum(y), np.cumsum(y * y)
    k = np.arange(5, n - 4)
    sse = (cq[k - 1] - cs[k - 1] ** 2 / k) + (cq[-1] - cq[k - 1] - (cs[-1] - cs[k - 1]) ** 2 / (n - k))
    at = int(k[np.argmin(sse)])
    a, b = float(np.median(y[:at])), float(np.median(y[at:]))
    d = np.where(np.arange(n) < at, y - a, y - b)
    spread = robust_scale(d)
    half = [abs(float(np.median(p[len(p) // 2:]) - np.median(p[:len(p) // 2]))) for p in (y[:at], y[at:]) if len(p) >= 8]
    if abs(b - a) < max(0.1 * abs(fit["level"]), 4 * spread) or np.abs(d).sum() > 0.6 * np.abs(fit["resid"]).sum() \
            or max(half, default=0) > 0.25 * abs(b - a):
        return None
    return at, a, b


def local_level(ser, width):
    """Running median by period number, so gaps in the dates don't shift the window."""
    full = ser.reindex(range(int(ser.index.min()), int(ser.index.max()) + 1))
    return full.rolling(width, center=True, min_periods=max(3, width // 4)).median().reindex(ser.index).to_numpy(float)


def weekday_pattern(fit, ser, ctx, local=False):
    """Weekday (28+ days) or month/quarter of the year (3+ or 4+ years) explains most of the (clipped) trend residuals."""
    need, least = {"hour": (96, 0.5), "day": (28, 0.5), "month": (36, 0.8), "quarter": (16, 0.8)}.get(ctx.per, (None, None))
    if need is None or ctx.kind != "date" or (ser.index.max() - ser.index.min() + 1) < need:
        return None
    resid = fit["resid"]
    if local:   # long series: measure against the level of the surrounding week (or day), so seasons don't hide the pattern
        near = ser.to_numpy(float) - local_level(ser, 25 if ctx.per == "hour" else 7)
        resid = np.where(np.isnan(near), 0.0, near)
    lowc, highc = np.percentile(resid, [5, 95])
    wd = np.array([ctx.season(i) for i in ser.index])
    ve = eta_sq(np.clip(resid, lowc, highc), wd)
    if ve < least:
        return None
    return ve, {int(w): float(np.median(resid[wd == w])) for w in np.unique(wd)}


def trend_entry(name, fit, extra=None):
    sf, ef = fit["sf"], fit["ef"]
    e = {"series": name, "direction": "up" if fit["slope"] > 0 else "down", "start_fit": num(sf), "end_fit": num(ef),
         "change_pct": num((ef - sf) / abs(sf) * 100) if sf != 0 else None, "slope_per_period": num(fit["slope"]),
         "periods": int(fit["n"]), "p_value": float(f"{fit['p']:.3g}"), "autocorrelated": bool(fit["ac"] > 0.5)}
    if extra:
        e.update(extra)
    return e


def is_reported(fit, p_limit=0.01):
    return fit["p"] < p_limit and fit["big"] and fit["slope"] != 0 and not fit["cyclic"]


def only_some_move(moving, rest):
    """True when at most half of the groups moved and the others stayed about flat, so the overall trend comes from a few groups."""
    def change(f):
        return abs(f["ef"] - f["sf"]) / (abs(f["level"]) or 1.0)
    return len(rest) >= len(moving) and float(np.median([change(f) for f in rest])) < 0.4 * min(change(f) for f in moving)


def series_for(ctx, valid_rows, values, name_col, one_per):
    """Per-period series for one numeric column (value, or sum and mean when periods hold several rows)."""
    d = pd.DataFrame({"i": ctx.idx[valid_rows], "v": values[valid_rows]}).dropna()
    if d.empty:
        return []
    if one_per:
        return [(name_col, d.groupby("i")["v"].first())]
    g = d.groupby("i")["v"]
    return [(f"{name_col} (sum)", g.sum()), (f"{name_col} (mean)", g.mean())]
# ---------------------------------------------------------------- analysis: outliers (R7, R8)
class Baseline:
    """Expected value for each row, the deviation from it, and the units (rows judged together) that set the spread."""

    def __init__(self, n):
        self.exp, self.d = np.full(n, np.nan), np.full(n, np.nan)
        self.units, self.grouped_by, self.logscale, self.how, self.widen = [], None, False, "median", 1.0
        self.floor = 0.0   # smallest spread that matters, for data that follow a pattern almost exactly


def skew_scale(vv, p10, med, p90):
    """np.cbrt or np.log for non-negative values with a clearly longer upper tail, whichever evens the tails out better; else None."""
    if (vv < 0).mean() > 0.01 or (p90 - med) <= 1.3 * (med - p10):
        return None
    if vv.min() == 0 and p90 <= 10 and (vv == np.round(vv)).all():
        return None   # small counts (errors per day): plain differences work better
    options = [np.cbrt] + ([np.log] if vv.min() > 0 else [])

    def unevenness(f):
        low, high = f(med) - f(p10), f(p90) - f(med)
        return abs(math.log(high / low)) if low > 0 and high > 0 else math.inf
    return min(reversed(options), key=unevenness)


def cutoff(n):
    """Score that counts as unusual: 3.5, rising with the number of values because more values reach further by chance."""
    return 4.0 if n < 40 else max(3.5, math.sqrt(2 * math.log(n)) + 0.4)


def far_rows(d, rows):
    s = robust_scale(d[rows])
    return rows & (np.abs(np.nan_to_num(d)) > cutoff(int(rows.sum())) * s) if s > 0 else np.zeros(len(d), bool)


def skew_adjust(B, v):
    """When values are non-negative and their ratios to the expected value have a clearly longer upper tail, judge the ratios on a
    cube-root or log scale, so ordinary large amounts are not flagged. Applies to trend, category and group baselines."""
    m = ~np.isnan(B.d)
    if m.sum() < 20 or B.exp[m].min() <= 0:
        return
    r = v[m] / B.exp[m]
    p10, med, p90 = np.percentile(r, [10, 50, 90])
    f = skew_scale(r, p10, med, p90) if med > 0 else None
    if f is None:
        return
    d, exp = B.d.copy(), B.exp.copy()
    before = after = np.zeros(len(v), bool)
    for u, _ in B.units:
        k = u & m
        if not k.any():
            continue
        mid = float(np.median(v[k] / B.exp[k]))
        if mid <= 0:
            return
        d[k] = f(v[k] / B.exp[k]) - float(f(mid))
        exp[k] *= mid
        before, after = before | far_rows(B.d, k), after | far_rows(d, k)
    if after.sum() < before.sum() and not (after & ~before).any():   # may only clear rows, never flag new ones
        B.d, B.exp, B.logscale = d, exp, True


class OutlierMixin:
    def row_x(self, one_per):
        """Position of each row on the period axis: the period number, plus its fraction through the period when periods hold several rows."""
        ctx = self.ctx
        x = (ctx.idx - ctx.lo).astype(float)
        return x if one_per else x + ctx.frac

    def line_baseline(self, B, v, ok, fit, one_per):
        """Residual of each row from a fitted line (and the weekday median when a weekday pattern exists)."""
        ctx = self.ctx
        m = ok & ctx.valid
        e = fit["icpt"] + fit["slope"] * self.row_x(one_per) if fit["trend"] else np.full(self.n, fit["level"])
        if fit["step"]:
            at, before, after = fit["step"]
            e = np.where(ctx.idx < at, before, after).astype(float)
        if fit["local"]:
            B.floor = 0.01 * float(np.subtract(*np.percentile(fit["y"], [95, 5])))
            e = np.array([fit["local"].get(i, np.nan) for i in ctx.idx], float)
            m = m & ~np.isnan(e)
        elif fit["weekday"]:
            wd = fit["weekday"]
            e = e + np.array([wd.get(ctx.season(i), 0.0) if good else 0.0 for i, good in zip(ctx.idx, ctx.valid)])
        B.exp[m], B.d[m] = e[m], v[m] - e[m]
        if fit["weekday"] and fit["n"] < 8 * len(fit["weekday"]) and ctx.per != "day":
            B.widen = 2.0 if fit["n"] < 6 * len(fit["weekday"]) and ctx.per == "hour" else 1.5   # few years per month: the fitted pattern follows the data closely, so ask for more
        return m

    def category_split(self, d, m):
        """A category column that explains at least half of the variance of the ranks of d (2 to 20 levels, 8+ rows each)."""
        best, bscore = None, 0.5
        for g in self.groups:
            gs = self.cl[g].to_numpy()
            mm = m & (gs != "")
            lv, cnt = np.unique(gs[mm], return_counts=True)
            if 2 <= len(lv) <= 20 and cnt.min() >= 8:
                es = eta_sq(pd.Series(d[mm]).rank().to_numpy(), gs[mm])
                if es >= bscore:
                    best, bscore = g, es
        return best

    def baseline(self, c, v, ok):
        B = Baseline(self.n)
        ctx = self.ctx
        if ctx and c in self.group_fits:
            return self.group_baseline(B, c, v, ok)
        fit = None
        if ctx:
            fit = self.fits.get(c if self.one_per else f"{c} (mean)")
        if fit and (fit["trend"] or fit["weekday"] or fit["step"] or fit["local"]):
            m = self.line_baseline(B, v, ok, fit, self.one_per)
            B.how, B.units = "trend", [(m, None)]
            if fit["trend"] and not fit["step"] and not fit["local"] and fit["ac"] > 0.5:
                self.limits.append(f"{c}: the residuals around its trend line are autocorrelated, so the pattern is curved or seasonal "
                                   "and moderate outliers in it may be missed")
            g = self.category_split(B.d, m)
            if g:
                gs = self.cl[g].to_numpy()
                B.grouped_by, B.units = g, []
                for lvl in np.unique(gs[m & (gs != "")]):
                    mm = m & (gs == lvl)
                    med = float(np.median(B.d[mm]))
                    B.exp[mm] += med
                    B.d[mm] -= med
                    B.units.append((mm, str(lvl)))
            return B
        g = self.category_split_raw(v, ok)
        if g:
            gs = self.cl[g].to_numpy()
            B.grouped_by, B.how = g, "category"
            for lvl in np.unique(gs[ok & (gs != "")]):
                m = ok & (gs == lvl)
                base = float(np.median(v[m]))
                B.exp[m], B.d[m] = base, v[m] - base
                B.units.append((m, str(lvl)))
            return B
        vv = v[ok]
        p10, med, p90 = np.percentile(vv, [10, 50, 90])
        scale = skew_scale(vv, p10, med, p90)
        B.logscale = scale is not None
        if scale:
            B.exp[ok], B.d[ok] = med, scale(vv) - float(scale(med))
        else:
            B.exp[ok], B.d[ok] = med, vv - med
        B.units = [(ok, None)]
        return B

    def category_split_raw(self, v, ok):
        best, bscore = None, 0.5
        for g in self.groups:
            gs = self.cl[g].to_numpy()
            m = ok & (gs != "")
            lv, cnt = np.unique(gs[m], return_counts=True)
            if 2 <= len(lv) <= 20 and cnt.min() >= 8:
                es = eta_sq(pd.Series(v[m]).rank().to_numpy(), gs[m])
                if es >= bscore:
                    best, bscore = g, es
        return best

    def group_baseline(self, B, c, v, ok):
        """Each row against its own group's trend line (levels without a reported trend use their median)."""
        g, lines = self.group_fits[c]
        gs = self.cl[g].to_numpy()
        ctx = self.ctx
        covered = np.zeros(self.n, bool)
        B.grouped_by, B.how = g, "group_trend"
        for lvl in np.unique(gs[ok & (gs != "")]):
            m = ok & (gs == lvl)
            fit = lines.get(lvl)
            if fit is not None and ctx is not None:
                x = self.row_x(fit["one_per"])
                e = fit["icpt"] + fit["slope"] * x
                m = m & ctx.valid
                B.exp[m], B.d[m] = e[m], v[m] - e[m]
            else:
                base = float(np.median(v[m]))
                B.exp[m], B.d[m] = base, v[m] - base
            B.units.append((m, str(lvl)))
            covered |= m
        rest = ok & ~covered
        if rest.any():
            base = float(np.median(v[rest]))
            B.exp[rest], B.d[rest] = base, v[rest] - base
            B.units.append((rest, None))
        return B

    def row_id(self, i):
        if self.idcol and self.idcol not in self.sens:
            return str(self.cl[self.idcol].iloc[i])
        return None

    def row_time(self, i):
        ax = self.axis
        if ax is None:
            return None
        if ax.kind == "ordinal":
            return ax.labels[i] or None
        if pd.notna(ax.ts.iloc[i]):
            return fmt_ts(ax.ts.iloc[i], self.tstyle)
        return None

    def row_outliers(self):
        out_all, heavy = [], []
        for c in self.numcols:
            v = self.cl[c].to_numpy(float)
            ok = ~np.isnan(v)
            if ok.sum() < 8:
                self.out_reason[c] = f"only {int(ok.sum())} usable values"
                if ok.sum() > 0:
                    self.limits.append(f"{c}: only {int(ok.sum())} usable values, so outliers were not tested")
                continue
            B = self.baseline(c, v, ok)
            if B.how != "median":
                skew_adjust(B, v)
            entries, kind = self.score_column(c, v, ok, B)
            if kind == "heavy":
                heavy.append(entries)
            else:
                out_all += entries
                if entries:
                    self.res["outliers_total"][c] = len(entries)
        out_all.sort(key=rank_key)
        keep = {id(e) for e in out_all[:10]}
        per_col = {}
        for e in out_all:
            per_col.setdefault(e["column"], []).append(e)
        for es in per_col.values():
            keep |= {id(e) for e in es[:3]}
        kept = [e for e in out_all if id(e) in keep]
        if len(kept) < len(out_all):
            counts = ", ".join(f"{c}: {n}" for c, n in self.res["outliers_total"].items() if n)
            self.limits.append(f"{len(out_all)} outliers were found in total ({counts}); only the {len(kept)} strongest are listed")
        self.res["outliers"] = [{k: x for k, x in e.items() if not k.startswith("_")} for e in kept]
        self.res["heavy_tail"] += heavy

    def make_entry(self, c, i, v, B, score, scale, med_abs):
        ex = B.exp[i]
        return {"column": c, "row": int(self.rown[i]), "clean_row": int(i + 1), "id": self.row_id(i), "time": self.row_time(i),
                "value": num(v[i]), "expected": num(ex), "ratio": num(v[i] / ex) if ex else None,
                "score": num(score[i], 3) if scale[i] > 0 else None, "grouped_by": B.grouped_by, "_dev": rel_dev(v[i], ex, med_abs)}

    def score_column(self, c, v, ok, B):
        """Score one column against its baseline. Returns (entries, 'list'|'heavy')."""
        n = self.n
        d, exp = B.d, B.exp
        tol = 1e-9 * (1.0 if B.logscale else float(np.nanmax(np.abs(v))))
        d[np.abs(d) < tol] = 0.0
        scales = np.full(n, np.nan)
        for m, _ in B.units:
            if m.sum():
                sc = robust_scale(d[m])
                if B.floor and sc < B.floor:
                    sc = B.floor
                scales[m] = 0.0 if sc <= tol else sc * B.widen
        good = ~np.isnan(d)
        if good.sum() < 8:
            self.out_reason[c] = f"only {int(good.sum())} usable values"
            self.limits.append(f"{c}: only {int(good.sum())} usable values, so outliers were not tested")
            return [], "list"
        self.out_tested.add(c)
        lost = int((ok & ~good).sum())
        if lost:
            self.limits.append(f"{c}: {lost} rows could not be placed against the trend or group lines (no usable time or group), so they were not tested for outliers")
        unscored, spikes = False, []
        for m, lvl in B.units:
            mm = m & good
            if not mm.any() or scales[mm][0] > 0:
                continue
            center = float(np.median(d[mm]))
            dev = np.where(mm & (np.abs(d - center) > tol))[0]
            if len(dev) == 0:
                continue  # constant (or constant within the level): nothing to score
            if len(dev) / mm.sum() > 0.1:
                unscored = True
            elif np.ptp(exp[mm]) > 0:
                spikes += list(dev)   # the expected value moves: report each with its own expected value and no score
            else:
                self.rare_values(c, mm, dev, v, exp, B, lvl)
        if unscored:
            self.limits.append(f"{c}: no measurable spread, so outliers were not scored")
            self.out_reason.setdefault(c, "no spread")
        with np.errstate(divide="ignore", invalid="ignore"):
            score = np.where(scales > 0, np.abs(d) / scales, 0.0)
        flagged = np.where(good & (score > cutoff(int(good.sum()))))[0]
        med_abs = float(np.median(np.abs(v[ok])))
        entries = [self.make_entry(c, i, v, B, score, scales, med_abs) for i in list(flagged) + spikes]
        entries.sort(key=rank_key)
        self.flag_periods[c] = {int(self.ctx.idx[i]) for i in list(flagged) + spikes} if self.ctx is not None else set()
        if len(flagged) > max(3, 0.2 * ok.sum()):
            self.limits.append(f"{c}: {len(flagged)} of {int(ok.sum())} values sit far from the typical value, so the column has several levels or a "
                               "pattern that was not identified; single outliers were not picked out")
            self.flag_periods[c] = set()
            return [], "list"
        if len(flagged) > max(3, 0.05 * ok.sum()):
            top = [{k: x for k, x in e.items() if not k.startswith("_")} for e in entries[:3]]
            return {"column": c, "count": int(len(flagged)), "of": int(ok.sum()), "top": top}, "heavy"
        return entries, "list"

    def rare_values(self, c, mm, dev, v, exp, B, lvl):
        """Rows that differ from a constant baseline whose spread is zero (a rare value among identical ones)."""
        rare = {"type": "rare_values", "column": c, "common_value": num(exp[mm][0]), "count": int(len(dev)),
                "rows": [int(self.rown[i]) for i in dev[:5]], "clean_rows": [int(i + 1) for i in dev[:5]],
                "ids": [self.row_id(i) for i in dev[:5]], "values": [num(v[i]) for i in dev[:5]]}
        if lvl is not None:
            rare["group"] = f"{B.grouped_by}={lvl}"
        self.quality.append(rare)
        if len(dev) > 5:
            self.limits.append(f"{c}: {len(dev)} rows differ from the common value {rare['common_value']}; only 5 are listed in `quality`")

    # outliers among whole periods
    def period_outliers(self):
        ctx = self.ctx
        flagged_counts = set()
        names = ["row count"] + [f"{c} (sum)" for c in self.numcols]
        for name in names:
            fit = self.fits.get(name)
            if fit is None:
                continue
            col = None if name == "row count" else name[:-6]
            if col and self.cl[col].dropna().isin([0, 1]).all():
                continue   # a yes/no flag has no unusual totals of its own
            entries = self.series_outliers(name, fit, col, flagged_counts)
            if name == "row count":
                flagged_counts = {e["_idx"] for e in entries}
            limit = max(3, 0.05 * len(fit["ser"]))
            if len(entries) > limit:
                top = [{k: x for k, x in e.items() if not k.startswith("_")} for e in entries[:3]]
                self.res["heavy_tail"].append({"column": name, "count": len(entries), "of": len(fit["ser"]), "top": top})
            else:
                self.res["period_outliers"] += [{k: x for k, x in e.items() if not k.startswith("_")} for e in entries]

    def count_explains(self, idx):
        """A period sum is not reported when the period holds a clearly different number of rows (that already explains it)."""
        counts = self.fits.get("row count")
        if counts is None or idx not in counts["ser"].index:
            return False
        med = float(np.median(counts["y"]))
        return med > 0 and abs(float(counts["ser"].loc[idx]) - med) >= 0.25 * med

    def series_outliers(self, name, fit, col, flagged_counts):
        ctx = self.ctx
        ser = fit["ser"]
        if len(ser) < 8:
            return []
        y, x = fit["y"], fit["x"]
        exp = fit["icpt"] + fit["slope"] * x if fit["trend"] else np.full(len(y), fit["level"])
        if fit["step"]:
            exp = np.where(ser.index.to_numpy() < fit["step"][0], fit["step"][1], fit["step"][2]).astype(float)
        if fit["local"]:
            exp = np.array([fit["local"][i] for i in ser.index], float)
        elif fit["weekday"]:
            exp = exp + np.array([fit["weekday"].get(ctx.season(i), 0.0) for i in ser.index])
        d = y - exp
        d[np.abs(d) < 1e-9 * max(1.0, float(np.max(np.abs(y))))] = 0.0
        scale = robust_scale(d)
        if scale > 0:
            hit = np.abs(d) / scale > 5
        else:
            dev = d != 0
            hit = dev if dev.sum() <= 0.1 * len(y) else np.zeros(len(y), bool)
        med_abs = float(np.median(np.abs(y)))
        out = []
        for k in np.where(hit)[0]:
            idx = int(ser.index[k])
            big = abs(d[k]) >= 0.25 * (abs(exp[k]) if exp[k] else med_abs)
            if name == "row count":
                big = big and abs(d[k]) >= 3 * math.sqrt(abs(exp[k]))
            if not big or (col and (idx in flagged_counts or idx in self.flag_periods.get(col, set()) or self.count_explains(idx))):
                continue
            out.append({"series": name, "period": ctx.label(idx), "value": num(y[k]), "expected": num(exp[k]),
                        "ratio": num(y[k] / exp[k]) if exp[k] else None, "score": num(abs(d[k]) / scale, 3) if scale > 0 else None,
                        "_idx": idx, "_dev": abs(d[k])})
        out.sort(key=lambda e: (e["score"] is not None, -(e["score"] or 0), -e["_dev"]))
        return out
# ---------------------------------------------------------------- analysis driver
def rel_dev(value, expected, med_abs):
    """Relative deviation used to order outliers that have no score."""
    if expected:
        return abs(value - expected) / abs(expected)
    return abs(value - expected) / med_abs if med_abs else math.inf


def rank_key(entry):
    """Unscored outliers with a deviation of 10% or more first, then scored ones by score, then small unscored ones."""
    dev = entry.get("_dev", math.inf)
    if entry["score"] is None:
        return (0 if dev >= 0.10 else 2, -dev)
    return (1, -entry["score"])


class Analysis(OutlierMixin):
    def __init__(self, C):
        self.C = C
        self.cl, self.roles, self.rown = C.cl, C.roles, C.rown
        self.n = len(C.rown)
        self.sens = set(C.sens)
        self.limits, self.quality, self.axis = C.limits, C.quality, C.axis
        self.res = {"time": {"column": None, "start": None, "end": None, "period": None, "periods": 0, "excluded_periods": [], "zone": None,
                             "ordinal": False, "missing_periods": 0, "gaps": []},
                    "trends": [], "group_trends": [], "weekday_patterns": [], "hour_patterns": [], "outliers": [], "outliers_total": {},
                    "period_outliers": [], "heavy_tail": [], "tests_run": {"trend_series": 0, "group_trend_series": 0}}
        self.numcols = [c for c in self.cl if self.roles[c] == "number" and c not in self.sens and c not in C.calendar_cols]
        self.ctx, self.fits, self.group_fits, self.one_per = None, {}, {}, True
        self.trend_tested, self.trend_reason, self.out_tested, self.out_reason = set(), {}, set(), {}
        self.flag_periods, self.short, self.cut = {}, {}, {}
        self.small, self.local = self.n < 8, False
        ids = [c for c in self.cl if self.roles[c] == "identifier" and c not in self.sens]
        self.groups = [c for c in self.cl if c not in self.sens and c not in C.calendar_cols and not (self.axis and c in self.axis.cols)
                       and (self.roles[c] == "category" or c in ids and groupable(self.cl[c][self.cl[c] != ""]))]
        self.idcol = next((c for c in ids if c not in self.groups and not set(name_tokens(c)) & ID_ANY and self.cl[c].nunique() >= 0.5 * self.n), None)
        self.tstyle = "d"

    def fine_analysis(self):
        """Trends of long daily or hourly data use weeks or days. Outliers must still be judged day by day (or hour by hour),
        or weekday and time-of-day patterns are lost. Returns a second Analysis on the finer periods, or None."""
        ctx = self.ctx
        if ctx.kind != "date":
            return None
        unit = "day" if 43200 <= ctx.gap <= 86400 * 1.5 else "hour" if 1800 <= ctx.gap <= 5400 else None
        dated = self.axis.ts.dropna()
        if unit is None and ctx.gap < 1800:   # readings every few minutes: judge them against the hour of the day
            steps = np.diff(np.unique(dated.to_numpy())) / np.timedelta64(1, "s")
            if (np.abs(steps - ctx.gap) <= 0.05 * ctx.gap).mean() >= 0.8 and dated.dt.floor("h").nunique() >= 48:
                unit = "hour"
        if unit is None and ctx.per in ("week", "month", "quarter") and dated.dt.normalize().nunique() >= 0.5 * ((dated.max() - dated.min()).days + 1):
            unit = "day"   # many timestamps per day
        if unit is None or ctx.per == unit or (unit == "day" and ctx.per == "hour"):
            return None
        span = int((dated.max() - dated.min()).total_seconds() // {"day": 86400, "hour": 3600}[unit]) + 1
        if span > FINE_MAX:
            self.limits.append(f"the data covers more than {FINE_MAX} {unit}s, so {'weekday' if unit == 'day' else 'time-of-day'} patterns were not "
                               "modelled; values that are normal for their " + ("weekday" if unit == "day" else "hour") + " may be listed as outliers")
            return None
        fine = Analysis(self.C)
        fine.limits, fine.tstyle, fine.local = [], ts_style(dated), True
        fine.ctx = build_period_ctx(self.axis, self.n, fine.limits, unit)
        return fine

    def take_outliers(self, fine):
        fine.trend_pass()
        fine.group_pass()
        keep = [l for l in fine.limits if "yearly pattern" in l]
        fine.limits = []
        fine.row_outliers()
        if not fine.one_per:
            fine.period_outliers()
        if fine.ctx.per == "hour":   # weekday patterns come from daily figures, whatever period the trends use
            days = self
            if self.ctx.per != "day":
                days = Analysis(self.C)
                days.limits, days.tstyle, days.local = [], self.tstyle, True
                days.ctx = build_period_ctx(self.axis, self.n, days.limits, "day")
                days.trend_pass()
            fine.res["weekday_patterns"] = days.res["weekday_patterns"]
        for k in ("weekday_patterns", "hour_patterns", "outliers", "outliers_total", "period_outliers", "heavy_tail"):
            self.res[k] = fine.res[k]
        self.out_tested, self.out_reason = fine.out_tested, {**self.out_reason, **fine.out_reason}
        self.limits += keep + fine.limits

    def run(self):
        fine = None
        self.note_untested_columns()
        self.fill_time()
        if not self.small and self.axis:
            self.ctx = build_period_ctx(self.axis, self.n, self.limits)
            if self.ctx:
                fine = self.fine_analysis()
                seen = self.axis.ts.dropna() if self.ctx.kind == "date" else []
                if len(seen) and self.ctx.per in ("hour", "day") and 14 <= (seen.max() - seen.min()).days + 1 < 28:
                    self.limits.append("the data covers fewer than 28 days, so weekday patterns were not tested")
                self.describe_periods()
                self.trend_pass()
                self.group_pass()
                self.find_gaps()
        if fine is not None:
            self.take_outliers(fine)
        elif not self.small:
            self.row_outliers()
            if self.ctx and not self.one_per:
                self.period_outliers()
        self.flush_short()
        return self.res

    def note_untested_columns(self):
        if self.small:
            self.limits.append(f"only {self.n} row{'' if self.n == 1 else 's'}, so only descriptive statistics are given; no trend or outlier tests were run")
        for c in self.cl:
            if self.roles[c] == "number" and c in self.sens:
                self.limits.append(f"{c}: treated as sensitive, so it was not analyzed")
                self.out_reason[c] = self.trend_reason[c] = "sensitive"
            elif self.roles[c] == "number" and c in self.C.calendar_cols:
                self.out_reason[c] = self.trend_reason[c] = "calendar part"
        for c in self.numcols:
            if self.small:
                self.out_reason[c] = self.trend_reason[c] = f"only {self.n} rows"

    def fill_time(self):
        t, ax = self.res["time"], self.axis
        if ax is None:
            return
        t["column"] = ax.name
        if ax.kind == "ordinal":
            t["ordinal"] = True
            labs = [l for l, x in zip(ax.labels, ax.num) if not np.isnan(x)]
            t["start"], t["end"] = (labs[0], labs[-1]) if labs else (None, None)
            t["period"] = ax.period
            return
        v = ax.ts.dropna()
        if len(v):
            self.tstyle = ts_style(v)
            t["start"], t["end"] = fmt_ts(v.min(), self.tstyle), fmt_ts(v.max(), self.tstyle)
            if self.tstyle != "d":
                t["zone"] = self.C.date_zones.get(ax.name)

    def describe_periods(self):
        ctx, t = self.ctx, self.res["time"]
        t["period"] = ctx.per
        t["periods"] = ctx.hi - ctx.lo + 1 - len(ctx.excl)
        for p in sorted(ctx.excl):
            t["excluded_periods"].append({"which": "last" if p == ctx.hi else "first", "period": ctx.label(p)})
        if ctx.excl:
            self.limits.append("partial " + " and ".join(e["which"] for e in t["excluded_periods"]) + " period left out of the trend tests: "
                               + ", ".join(e["period"] for e in t["excluded_periods"]))

    # trends
    def trend_pass(self):
        ctx = self.ctx
        rows_per = pd.Series(ctx.idx[ctx.valid]).value_counts()
        self.one_per = bool(rows_per.max() == 1)
        cands = [] if self.one_per else [("row count", None, rows_per.sort_index())]
        for c in self.numcols:
            for name, ser in series_for(ctx, ctx.valid, self.cl[c].to_numpy(float), c, self.one_per):
                cands.append((name, c, ser))
            if c not in {x[1] for x in cands}:
                self.trend_reason[c] = "no values"
        for name, col, ser in cands:
            ser = ser[[i not in ctx.excl for i in ser.index]]
            if len(ser) < 8:
                self.short.setdefault(len(ser), []).append(name)
                if col:
                    self.trend_reason.setdefault(col, f"only {len(ser)} periods")
                continue
            self.res["tests_run"]["trend_series"] += 1
            fit = trend_fit(ser, ctx)
            wp = weekday_pattern(fit, ser, ctx, self.local)
            if wp:
                fit["weekday"] = wp[1]
                if ctx.per == "hour":
                    self.res["hour_patterns"].append({"series": name, "variance_explained": num(wp[0], 3),
                                                      "median_residual_by_hour": {str(k): num(v) for k, v in wp[1].items()}})
                elif ctx.per != "day":
                    self.limits.append(f"{name}: follows a yearly pattern, so each {ctx.per} was compared with the same {ctx.per} of other years")
                else:
                    self.res["weekday_patterns"].append({"series": name, "variance_explained": num(wp[0], 3),
                                                     "median_residual_by_weekday": {str(k): num(v) for k, v in wp[1].items()}})
            fit["ser"] = ser
            self.fits[name] = fit
            if col:
                self.trend_tested.add(col)
                self.trend_reason.pop(col, None)
            if is_reported(fit):
                fit["trend"] = True
                self.res["trends"].append(trend_entry(name, fit))
            else:
                if fit["weekday"] and not self.local:   # no reported slope: judge days against a flat level plus their weekday
                    wd = np.array([ctx.season(i) for i in ser.index])
                    fit["weekday"] = {int(w): float(np.median(fit["y"][wd == w])) - fit["level"] for w in np.unique(wd)}
            if not fit["weekday"]:
                self.describe_shape(name, fit, ser)
            if self.local:
                self.set_local(fit, ser)
            elif fit["trend"] and fit["ac"] > 0.5 and not fit["weekday"] and not fit["step"]:
                self.try_growth(fit)

    def set_local(self, fit, ser):
        """Expected level that follows slow movement (seasons, curves) when a line or flat level fits badly."""
        y = ser.to_numpy(float)
        season = np.array([fit["weekday"].get(self.ctx.season(i), 0.0) for i in ser.index]) if fit["weekday"] else np.zeros(len(y))
        flat = y - season
        base = fit["icpt"] + fit["slope"] * fit["x"] if fit["trend"] else np.full(len(y), float(np.median(flat)))
        if fit["step"]:
            return
        r = flat - base
        moving = np.std(r[:-1]) > 0 and np.std(r[1:]) > 0 and float(pd.Series(r).rank().autocorr()) > 0.3
        level = local_level(pd.Series(flat, index=ser.index), 49 if self.ctx.per == "hour" else 29) if moving else base
        level = np.where(np.isnan(level), base, level)
        exp = level + season
        if fit["weekday"] and y.min() > 0 and level.min() > 0:   # weekends at half the weekday level: a ratio may fit better than a difference
            keys = pd.Series([self.ctx.season(i) for i in ser.index])
            near = np.where(level > 0, y / level, np.nan)
            factor = pd.Series(near).groupby(keys).transform("median").to_numpy()
            smooth = local_level(pd.Series(y / factor, index=ser.index), 49 if self.ctx.per == "hour" else 29) if moving else level
            smooth = np.where(np.isnan(smooth), level, smooth)
            if np.abs(y - smooth * factor).sum() < 0.9 * np.abs(y - exp).sum():
                exp = smooth * factor
        if self.ctx.per == "hour":
            exp = self.weekly_hours(ser, y, exp)
        fit["local"] = dict(zip(ser.index, exp))

    def weekly_hours(self, ser, y, exp):
        """Hourly data often has a different daily curve at weekends, or on each weekday. Use one when it fits clearly better."""
        days = (ser.index.max() - ser.index.min() + 1) / 24
        starts = [period_start(i, "hour") for i in ser.index]
        hour, wday = np.array([s.hour for s in starts]), np.array([s.weekday() for s in starts])
        moving, plain, chosen = np.abs(y - exp).sum(), None, None
        for need, keys in ((21, hour), (21, hour + 24 * (wday > 4)), (42, hour + 24 * wday)):
            if days < need:
                continue
            fits = []
            for ratio in (False, True) if y.min() > 0 else (False,):
                s = pd.Series(y).groupby(keys).transform("median").to_numpy()
                for _ in range(2):   # pattern, then the slow level around it, then the pattern again
                    rest = y / s if ratio else y - s
                    level = local_level(pd.Series(rest, index=ser.index), 169)
                    level = np.where(np.isnan(level) | (ratio & (level <= 0)), np.median(rest), level)
                    s = pd.Series(y / level if ratio else y - level).groupby(keys).transform("median").to_numpy()
                e = s * level if ratio else s + level
                fits.append((np.abs(y - e).sum(), e))
            err, e = min(fits, key=lambda f: f[0])
            if plain is None:
                plain = err
            elif err < 0.85 * (chosen[0] if chosen else plain):
                chosen = err, e
        # a fixed weekly curve beats the two-day running level at equal fit: at a weekend's edge one wrong hour can pull that level to itself
        if chosen and chosen[0] < 1.15 * moving:
            return chosen[1]
        return exp

    def try_growth(self, fit):
        """Use a constant-percentage growth curve as the expected value when it fits far better than the straight line."""
        y, x = fit["y"], fit["x"]
        if y.min() <= 0:
            return
        slope, icpt = theil_sen(x, np.log(y))
        curve = np.exp(icpt + slope * x)
        if np.abs(y - curve).sum() < 0.5 * np.abs(fit["resid"]).sum():
            fit["local"] = dict(zip(fit["ser"].index, curve))

    def describe_shape(self, name, fit, ser):
        """Say so when a straight line is the wrong picture: one jump between two levels, or a level that moves up and down."""
        y, ctx = fit["y"], self.ctx
        step = find_step(y, fit)
        if step:
            k, a, b = step
            fit["step"] = (int(ser.index[k]), a, b)
            self.limits.append(f"{name}: changed in one step around {ctx.label(ser.index[k])}, from about {num(a, 2):g} to about {num(b, 2):g}, "
                               "rather than gradually; describe it as a jump, not a steady trend")
        elif not fit["trend"] and fit["ac"] > 0.5 and len(y) >= 16:
            means = [float(np.median(p)) for p in np.array_split(y, 8)]
            hi, lo = int(np.argmax(means)), int(np.argmin(means))
            if means[hi] - means[lo] >= 0.1 * abs(fit["level"]):
                at = [ctx.label(p[len(p) // 2]) for p in np.array_split(ser.index.to_numpy(), 8)]
                self.limits.append(f"{name}: no steady trend, but the level moves up and down (seasonal or curved): lowest about {num(means[lo], 2):g} around "
                                   f"{at[lo]}, highest about {num(means[hi], 2):g} around {at[hi]}")

    def flush_short(self):
        for k, names in sorted(self.short.items()):
            self.limits.append(f"{', '.join(names)}: only {k} periods, so trends were not tested")

    # groups
    def group_pass(self):
        ctx = self.ctx
        plan = []
        for g in self.groups:
            gs = self.cl[g].to_numpy()
            levels = [l for l in pd.unique(gs) if l != ""]
            if not 2 <= len(levels) <= 20:
                continue
            for lvl in levels:
                plan += self.level_series(g, lvl, gs)
        total = len(plan)
        run = plan[:MAX_GROUP_TESTS]
        if total > len(run):
            self.limits.append(f"group trend tests: {total - len(run)} of {total} were not run (limit {MAX_GROUP_TESTS})")
        if not run:
            return
        self.res["tests_run"]["group_trend_series"] = len(run)
        fits = [(g, lvl, name, col, trend_fit(ser, ctx), one) for g, lvl, name, col, ser, one in run]
        limit = 0.01 / len(run)
        sig = {}
        for g, lvl, name, col, fit, one in fits:
            fit["one_per"] = one
            if is_reported(fit, limit):
                sig.setdefault((g, name, col), []).append((lvl, fit))
        for (g, name, col), items in sig.items():
            dirs = {"up" if f["slope"] > 0 else "down" for _, f in items}
            overall = self.overall_direction(name)
            rest = [f for g2, lvl, n2, _, f, _ in fits if (g2, n2) == (g, name) and lvl not in {l for l, _ in items}]
            if len(dirs) == 2 or overall is None or any(d != overall for d in dirs) or only_some_move([f for _, f in items], rest):
                for lvl, f in items:
                    self.res["group_trends"].append(trend_entry(name, f, {"group_column": g, "group": str(lvl)}))
                if col:
                    self.group_fits.setdefault(col, (g, {}))[1].update({lvl: f for lvl, f in items})

    def level_series(self, g, lvl, gs):
        ctx = self.ctx
        m = ctx.valid & (gs == lvl)
        if m.sum() < 8:
            return []
        rp = pd.Series(ctx.idx[m]).value_counts()
        one = bool(rp.max() == 1)
        cands = [] if one else [("row count", None, rp.sort_index())]
        for c in self.numcols:
            v = self.cl[c].to_numpy(float)
            d = pd.DataFrame({"i": ctx.idx[m], "v": v[m]}).dropna()
            if len(d):
                cands.append((c if one else f"{c} (mean)", c, d.groupby("i")["v"].mean()))
        out = []
        for name, col, ser in cands:
            ser = ser[[i not in ctx.excl for i in ser.index]]
            if len(ser) >= 8:
                out.append((g, lvl, name, col, ser, one))
        return out

    def overall_direction(self, name):
        base = re.sub(r" \((mean|sum)\)$", "", name)
        for k in (name, base, f"{base} (mean)"):
            f = self.fits.get(k)
            if f is not None:
                return ("up" if f["slope"] > 0 else "down") if f["trend"] else None
        return None

    # gaps in time
    def find_gaps(self):
        ax, ctx, t = self.axis, self.ctx, self.res["time"]
        if ax.kind == "ordinal":
            present = sorted(set(ctx.idx[ctx.valid].tolist()))
            expected = list(range(ctx.lo, ctx.hi + 1))
            unit, label = ax.period, lambda i: str(i)
        else:
            tv = ax.ts.dropna()
            secs = (tv - EPOCH).dt.total_seconds().to_numpy()
            u = np.unique(secs)
            gap = float(np.median(np.diff(u)))
            diffs = np.diff(u)
            if gap < 3600 and (diffs == gap).mean() >= 0.9:
                step = int(gap)
                cad = (secs // step).astype(np.int64)
                unit, label = f"{step}-second step", lambda i: pd.Timestamp(int(i) * step, unit="s").strftime("%Y-%m-%d %H:%M:%S")
                wd = None
            else:
                unit = next(per for per, ln in PERIODS if ln >= gap) if gap <= PERIODS[-1][1] else "year"
                cad = period_index(tv, unit)
                label = lambda i: fmt_ts(period_start(i, unit), "m" if unit == "hour" else "d")
                wd = {period_start(i, unit).weekday() for i in set(cad.tolist())} if unit == "day" else None
            present = sorted(set(cad.tolist()))
            lo, hi = present[0], present[-1]
            if hi - lo + 1 > 2_000_000:
                return
            have = set(present)
            expected = [i for i in range(lo, hi + 1) if wd is None or i in have or period_start(i, unit).weekday() in wd]
        have = set(present)
        missing = [i for i in expected if i not in have]
        if not missing:
            return
        runs, cur = [], []
        for i in expected:
            if i in have:
                if cur:
                    runs.append(cur)
                cur = []
            else:
                cur.append(i)
        if cur:
            runs.append(cur)
        runs.sort(key=lambda r: (-len(r), r[0]))
        longest = runs[0]
        plural = unit if unit.endswith("step") else unit + "s"
        one_unit = unit if unit.endswith("step") else unit
        span = f"{label(longest[0])} to {label(longest[-1])}" if len(longest) > 1 else label(longest[0])
        cov = len(present) / len(expected)
        more = f"; there are {len(runs)} separate stretches and the 5 longest are in findings.json" if len(runs) > 5 and cov >= 0.7 else ""
        if cov >= 0.7:
            t["missing_periods"] = len(missing)
            t["gaps"] = [{"from": label(r[0]), "to": label(r[-1]), "count": len(r)} for r in runs[:5]]
            self.limits.append(f"{len(missing)} of {len(expected)} expected {plural} have no rows; the longest missing stretch is {span} ({len(longest)} {plural if len(longest) != 1 else one_unit}){more}")
        else:
            self.limits.append(f"rows exist for {('fewer than 1%' if cov < 0.01 else 'only ' + format(cov, '.0%'))} of the {plural} between the first and last, so the timing is irregular; "
                               f"the longest stretch without data is {span} ({len(longest)} {plural if len(longest) != 1 else one_unit})")
# ---------------------------------------------------------------- audit before writing (R9)
STRICT_TIME_WORDS = {"date", "time", "timestamp", "datetime", "created", "updated", "epoch", "unix"}
MONTH_WORD_RE = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b[^\n]*\d|\d[^\n]*\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", re.I)
DIGIT_GROUPS_RE = re.compile(r"\d+\s*[/\-:]\s*\d+|\b\d{1,2}\.\d{1,2}\.\d{4}\b|\b\d{4}\.\d{1,2}\.\d{1,2}\b|\d+:\d+")
LABEL_RE = re.compile(r"[A-Za-z][A-Za-z_\-]*[\d.]+")


def strict_time_name(name):
    toks = name_tokens(name)
    return bool(set(toks) & STRICT_TIME_WORDS) or bool(toks and toks[-1] in END_WORDS)


def sample_list(values, k=3):
    return ", ".join(f"`{clip(v, 24)}`" for v in list(dict.fromkeys(values))[:k])


def looks_numeric_unread(text_col):
    """(parsed count, total, failing samples) when at least half the values are mostly digits but the column was not read; else None."""
    vals = [v for v in text_col if v != ""]
    if not vals:
        return None
    if sum(v[:1] in "[{" for v in vals) >= 0.5 * len(vals):
        return None
    heavy = [v for v in vals if not LABEL_RE.fullmatch(v) and sum(ch.isdigit() for ch in v) >= 0.5 * len(v.replace(" ", ""))]
    if len(heavy) < 0.5 * len(vals):
        return None
    uniq = list(dict.fromkeys(vals))
    res = parse_numbers(uniq)
    parsed = sum(res.values.get(v) is not None for v in vals)
    return parsed, len(vals), [v for v in vals if res.values.get(v) is None]


def looks_date_unread(c, role, text_col):
    """Why a column not read as dates still looks like one, or None."""
    reasons = []
    vals = [v for v in text_col if v != ""]
    bare_t = name_tokens(c)[-1:] == ["t"] and not (set(name_tokens(c)) & STRICT_TIME_WORDS)
    if strict_time_name(c) and not (bare_t and role in ("text", "category") and
                                    sum(any(ch.isdigit() for ch in v) for v in vals) < 0.5 * max(1, len(vals))):
        reasons.append("its name says it is a time")
    if vals and role in ("text", "category"):
        vals = [v for v in vals if not LABEL_RE.fullmatch(v)]
        if not vals:
            pass
        elif sum(bool(MONTH_WORD_RE.search(v)) for v in vals) >= 0.5 * len(vals):
            reasons.append("most values contain a month name and a number")
        elif sum(bool(DIGIT_GROUPS_RE.search(v)) for v in vals) >= 0.5 * len(vals):
            reasons.append("most values are digit groups joined by / - . or :")
    return " and ".join(reasons) or None




INCOME_RE = re.compile(r"\b(?:income|revenues?|sales|fees? earned)\b", re.I)
EXPENSE_RE = re.compile(r"\b(?:expenses?|costs?|cogs|rent|payroll|wages|salar(?:y|ies)|utilities|insurance|depreciation|supplies)\b", re.I)
DERIVED_RE = re.compile(r"\b(?:net (?:income|profit|loss|operating income)|gross profit|operating income|ebitda)\b", re.I)


def audit(C, A):
    """Last line of defence: add a limits entry for anything that was skipped and not yet mentioned. Never changes data."""
    L = C.limits
    text = C.text
    numeric_unread, date_like = {}, {}
    for c in C.cl:
        if C.roles[c] in ("text", "category", "identifier") and len(C.cl[c]) >= 4 and C.cl[c].nunique() >= 0.5 * len(C.cl[c]):
            labels = " | ".join(C.cl[c].astype(str).unique()[:200])
            if INCOME_RE.search(labels) and EXPENSE_RE.search(labels):
                L.append(f"`{c}`: the rows mix income and expense lines" + (" and derived lines such as net income" if DERIVED_RE.search(labels) else "")
                         + ", so totals, averages and outliers taken across all rows mean nothing; read each line on its own")
                break
    nested = [c for c in C.cl if (text[c] != "").any() and text[c][text[c] != ""].str.startswith("[").mean() >= 0.5]
    if nested:
        L.append(f"{join_names(nested)}: each value is a nested list that was not expanded, so nothing inside it was analyzed; "
                 "convert the source to one row per list entry and rerun to include it")
    for c in C.cl:
        role = C.roles[c]
        if role in ("identifier", "number", "date") and not (role == "number" and strict_time_name(c)):
            continue
        if c in C.sens or (C.axis and c in C.axis.cols):
            continue
        col = text[c]
        if role in ("text", "category") and c not in C.unread:
            r = looks_numeric_unread(col)
            if r:
                numeric_unread[c] = r
        if role != "date":
            why = looks_date_unread(c, role, col)
            if why and not (role == "number" and not strict_time_name(c)):
                date_like[c] = why
    for c, (parsed, total, bad) in numeric_unread.items():
        if c in date_like and not C.unread.get(c):
            continue
        L.append(f"`{c}` looks numeric but was not read as numbers ({parsed} of {total} values parsed, for example {sample_list(bad)})")
    for c, why in date_like.items():
        if c in C.unread:
            continue
        col = [v for v in text[c] if v != ""]
        bad = sample_list(col)
        L.append(f"`{c}` looks like a date ({why}) but could not be read as dates (for example {bad}), so it was not used as a time axis" + (", and no column was recognised as a date, so trends were not tested" if C.axis is None and len(date_like) == 1 and not C.unread else ""))
    if C.axis is None and C.private_dates:
        L.append(f"the only date column(s), {join_names(C.private_dates)}, are personal data and were not used as a time axis, so trends were not tested")
    elif C.axis is None and not (len(date_like) == 1 and not C.unread):
        extra = ""
        names = [f"`{c}`" for c in dict.fromkeys(list(date_like) + [u for u in C.unread if u not in C.unread_num])]
        if names:
            extra = "; date-like columns that were not read: " + ", ".join(names)
        L.append("no column was recognised as a date, so trends were not tested" + extra)
    if C.axis is None and not any(C.roles[c] in ("number", "date") for c in C.cl):
        L.append("no column holds numbers or dates, so there is nothing to measure; the source may be text rather than a data table")
    not_tested = {}
    for c in [c for c in C.cl if C.roles[c] == "number"]:
        if c in A.out_tested:
            continue
        reason = A.out_reason.get(c, "no values to test" if not C.cl[c].notna().any() else "not tested")
        if reason == "sensitive" or reason.startswith("only") or reason == "no spread":
            continue
        not_tested.setdefault(reason, []).append(c)
    for reason, cols in not_tested.items():
        plural = len(cols) > 1
        what = (f"{'are' if plural else 'is a'} calendar part{'s' if plural else ''}, not {'measures' if plural else 'a measure'}, "
                "so " + ("they were" if plural else "it was") + " not tested for trends or outliers") if reason == "calendar part" \
            else f"{'were' if plural else 'was'} not tested for trends or outliers ({reason})"
        L.append(f"{join_names(cols)} {what}")
    if C.axis is not None and A.ctx is not None:
        untested = {}
        for c in A.numcols:
            if c not in A.trend_tested and not A.trend_reason.get(c, "").startswith(("only", "sensitive", "calendar")):
                untested.setdefault(A.trend_reason.get(c, "not tested"), []).append(c)
        for reason, cols in untested.items():
            L.append(f"{join_names(cols)}: not tested for trends ({reason})")
# ---------------------------------------------------------------- output
def sanitize(o):
    if isinstance(o, dict):
        return {str(k): sanitize(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [sanitize(v) for v in o]
    if isinstance(o, np.generic):
        o = o.item()
    if isinstance(o, float) and not math.isfinite(o):
        return None
    return o


def source_slug(src):
    if re.match(r"https?://", src, re.I):
        p = urllib.parse.urlsplit(src)
        base = p.netloc + p.path
    else:
        base = os.path.splitext(os.path.basename(src))[0]
    return re.sub(r"[^A-Za-z0-9]+", "-", base).strip("-")[:40] or "data"


def unique_dir(path):
    cand, n = path, 2
    while os.path.exists(cand) and os.listdir(cand):
        cand, n = f"{path}-{n}", n + 1
    return cand


def write_clean_csv(C, out_dir):
    frame = pd.DataFrame({c: C.cl[c] for c in C.cl})
    for c in frame.columns:
        if C.roles[c] == "date":
            st = ts_style(frame[c])
            zone = C.date_zones.get(c)
            fmt = "%Y-%m-%d" if st == "d" else ("%Y-%m-%dT%H:%M:%SZ" if zone == "UTC" else "%Y-%m-%dT%H:%M:%S")
            if st != "d" and zone == "mixed":
                C.limits.append(f"{c}: some times had a zone (converted to UTC) and some did not, so no zone is stated in clean.csv")
            frame[c] = frame[c].dt.strftime(fmt).fillna("")
    frame.to_csv(os.path.join(out_dir, "clean.csv"), index=False, encoding="utf-8", float_format="%.15g")


def run(args):
    headers = resolve_pairs(args.header, "--header")
    params = resolve_pairs(args.param, "--param")
    df, meta, info = extract(args, headers, params)
    df = standardize(df, args, info)
    C = Cleaner(df, args, info)
    C.limits = list(info["limits"])
    C.run()
    if meta["possibly_incomplete"]:
        C.limits.append("the data may be incomplete: " + meta["reason"])
    A = Analysis(C)
    res = A.run()
    audit(C, A)
    if len(C.cols) > 60:
        C.limits.append(f"{len(C.cols) - 60} columns beyond the first 60 are not detailed")
    out_dir = unique_dir(args.out or os.path.join("etl-output", f"{source_slug(args.source)}-{time.strftime('%Y%m%d-%H%M%S')}"))
    os.makedirs(out_dir, exist_ok=True)
    write_clean_csv(C, out_dir)
    findings = {"source": redact_source(args.source), "output_dir": os.path.abspath(out_dir), "rows_raw": C.rows_raw,
                "rows_clean": len(C.rown), "extract": meta, "columns": C.cols[:60], "cleaning": info["notes"] + C.log,
                "quality": C.quality, "sensitive_columns": C.sens, **res, "limits": C.limits}
    text = redact(json.dumps(sanitize(findings), ensure_ascii=False, indent=2, allow_nan=False))
    with open(os.path.join(out_dir, "findings.json"), "w", encoding="utf-8") as f:
        f.write(text)
    print(f"Output folder: {os.path.abspath(out_dir)}")
    print(f"Rows: {C.rows_raw} raw, {len(C.rown)} clean")
    print(f"Trends: {len(res['trends'])}; outliers: {len(res['outliers'])}; period outliers: {len(res['period_outliers'])}; "
          f"heavy-tail columns: {len(res['heavy_tail'])}; limits: {len(C.limits)}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Extract, clean and analyze a dataset; writes clean.csv and findings.json.")
    ap.add_argument("source", help="http(s) URL or local file path")
    ap.add_argument("--header", action="append", default=[], help="NAME=VALUE request header (VALUE may be env:VAR)")
    ap.add_argument("--param", action="append", default=[], help="NAME=VALUE query parameter (VALUE may be env:VAR)")
    ap.add_argument("--records", help="dot path to the list of records in JSON")
    ap.add_argument("--dayfirst", action="store_true", help="assume day before month when ambiguous")
    ap.add_argument("--decimal", choices=["comma", "dot"], help="decimal mark to assume for ambiguous numbers such as 1.500")
    ap.add_argument("--as-is", action="store_true", help="keep the source layout: do not turn period columns or nested lists into rows")
    ap.add_argument("--max-pages", type=int, default=MAX_PAGES_DEFAULT)
    ap.add_argument("--out", help="output folder (default etl-output/<slug>-<timestamp>)")
    args = ap.parse_args()
    try:
        return run(args)
    except EtlError as e:
        print(redact(f"ERROR {e.stage}: {e.msg}. {e.hint}".strip()), file=sys.stderr)
        return e.code
    except Exception as e:  # unexpected
        print(redact(f"ERROR internal: {type(e).__name__}: {e}. Convert the source to a plain CSV and retry."), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
