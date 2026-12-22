#!/usr/bin/env python3
"""ETL snapshot: extract a dataset, clean it, analyze it, save clean.csv and findings.json.

Usage: etl.py SOURCE [--header NAME=VALUE]... [--param NAME=VALUE]... [--records DOT.PATH]
                     [--dayfirst] [--max-pages N] [--out DIR]
SOURCE is an http(s) URL (GET only) or a local file path. A value of env:VAR is read
from the environment. Exit codes: 0 ok, 2 bad usage, 3 extraction failed, 4 no data rows.
"""
import argparse
import csv
import datetime as dt
import io
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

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


# ---------------------------------------------------------------- extract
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
                return r.status, r.headers, body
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
    raise EtlError("extract", "request failed", "Try again later.")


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


def scalar_str(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def flatten(d, prefix=""):
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict) and v:
            out.update(flatten(v, key + "."))
        else:
            out[key] = scalar_str(v)
    return out


def find_candidates(obj, path, depth, found):
    if isinstance(obj, dict) and depth <= 3:
        for k, v in obj.items():
            p = f"{path}.{k}" if path else k
            if isinstance(v, list) and v and all(isinstance(i, dict) for i in v):
                found.append((p, len(v)))
            elif isinstance(v, dict):
                find_candidates(v, p, depth + 1, found)


def get_path(obj, path):
    for part in path.split("."):
        if isinstance(obj, dict) and part in obj:
            obj = obj[part]
        else:
            raise EtlError("extract", f"records path '{path}' not found in the JSON", "Check --records.")
    return obj


ERR_KEYS = ("error", "errors", "message")
META_KEYS = {"total", "total_count", "count", "page", "pages", "per_page", "limit", "offset", "status", "success",
             "ok", "next", "previous", "prev", "has_more", "code", "error", "errors", "message"}
EMPTY_KEYS = ("data", "results", "items", "records", "rows", "features", "entries")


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
    return [{k: scalar_str(d[k][i]) for k in keys} for i in range(len(d[keys[0]]))]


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


def json_rows(obj, records):
    """Return (list of flat row dicts, path used, other candidate paths)."""
    path, others = None, []
    if records:
        obj = get_path(obj, records)
        path = records
        if isinstance(obj, dict):
            keys = columnar_keys(obj)
            if keys:
                return columns_to_rows(obj, keys), path, []
    elif isinstance(obj, dict):
        found = []
        find_candidates(obj, "", 1, found)
        found = [t for t in found if t[0].split(".")[0].lower() not in ("error", "errors")]
        if found:
            found.sort(key=lambda t: -t[1])
            path = found[0][0]
            others = [p for p, _ in found[1:]]
            obj = get_path(obj, path)
        else:
            keys = columnar_keys(obj)
            if keys and len(obj[keys[0]]) > 0:
                return columns_to_rows(obj, keys), "(columns)", []
            if obj.get("error") or obj.get("errors") or (
                    "message" in obj and not any(isinstance(v, list) for k, v in obj.items() if k != "message")):
                raise EtlError("extract", "the response is an error message, not data: " + redact(scalar_str(
                    obj.get("error") or obj.get("errors") or obj.get("message"))[:120]),
                    "Check the URL and credentials, or supply the data directly.")
            for k in EMPTY_KEYS:
                if isinstance(obj.get(k), list) and not obj[k]:
                    raise EtlError("extract", f"the source returned no records ('{k}' is an empty list)",
                                   "Check the query or date range, or supply a different source.", 4)
            if keys is not None:
                return [], "(columns)", []
            cols, empties = [], []
            nested_search(obj, "", 1, True, cols, empties)
            if cols:
                cols.sort(key=lambda t: -t[1])
                path = cols[0][0]
                return columns_to_rows(get_path(obj, path), columnar_keys(get_path(obj, path))), path, [p for p, _ in cols[1:]]
            if empties:
                raise EtlError("extract", f"the source returned no records ('{empties[0]}' is an empty list)",
                               "Check the query or date range, or supply a different source.", 4)
            return [flatten(obj)], "(single object)", []
    if isinstance(obj, dict):
        return [flatten(obj)], path, others
    if not isinstance(obj, list):
        raise EtlError("extract", "the JSON has no list of records", "Supply a CSV, or give --records.")
    if obj and all(isinstance(i, dict) for i in obj):
        return [flatten(i) for i in obj], path, others
    if obj and all(isinstance(i, list) for i in obj):
        first = obj[0]
        has_header = all(isinstance(c, str) for c in first) and len(obj) > 1 and \
            any(not isinstance(c, str) for r in obj[1:] for c in r)
        names = [str(c) for c in first] if has_header else [f"col{i+1}" for i in range(max(len(r) for r in obj))]
        body = obj[1:] if has_header else obj
        return [{names[i] if i < len(names) else f"col{i+1}": scalar_str(c) for i, c in enumerate(r)} for r in body], path, others
    return [{"value": scalar_str(i)} for i in obj], path, others


def rows_to_frame(rows):
    keys = list(dict.fromkeys(k for r in rows for k in r))
    return pd.DataFrame({k: [r.get(k, "") for r in rows] for k in keys}, dtype=str)


def _is_num(s):
    try:
        float(s.replace(",", ""))
        return s.strip() != ""
    except ValueError:
        return False


def text_table(text):
    """Parse delimited text. Returns (rows, fmt, notes)."""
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

    cands = [("tab", lambda: csv_rows("\t")), ("comma", lambda: csv_rows(",")), ("semicolon", lambda: csv_rows(";")),
             ("pipe", pipe_rows), ("spaces", space_rows)]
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
        best = ("single", [(n, [l.strip()]) for n, l in enumerate(lines, 1) if l.strip()])
    name, rows = best
    header = rows[0][1]
    ncol = len(header)
    notes = []
    bad = [n for n, r in rows[1:] if len(r) != ncol]
    if len(rows) > 1 and len(bad) > 0.10 * (len(rows) - 1):
        raise EtlError("extract", f"{len(bad)} of {len(rows)-1} rows have a different number of columns than the header "
                       f"(first lines: {bad[:5]})", "Fix the layout or convert the source to CSV.")
    sep = {"tab": "\t", "comma": ",", "semicolon": ";", "pipe": "|", "spaces": "  "}.get(name, " ")
    fixed = []
    for n, r in rows:
        if len(r) < ncol:
            r = r + [""] * (ncol - len(r))
        elif len(r) > ncol:
            r = r[:ncol - 1] + [sep.join(r[ncol - 1:])]
        fixed.append(r)
    if bad:
        notes.append({"action": "fix_row_width", "column": None, "count": len(bad), "examples": bad[:5]})
    return fixed, name, notes


def table_frame(rows):
    header = [h.strip() for h in rows[0]]
    body = rows[1:]
    notes = []
    if header and all(_is_num(h) for h in header):
        header = [f"col{i+1}" for i in range(len(header))]
        body = rows
        notes.append({"action": "numeric_header", "column": None, "count": len(header), "examples": ["named columns col1..."]})
    seen, names = {}, []
    for i, h in enumerate(header):
        h = h or f"col{i+1}"
        if h in seen:
            seen[h] += 1
            h = f"{h}_{seen[h]}"
        else:
            seen[h] = 1
        names.append(h)
    df = pd.DataFrame({n: [r[i] for r in body] for i, n in enumerate(names)}, dtype=str)
    return df, notes


def parse_payload(text, hint_ext, records, ctype=""):
    """Return (df, fmt, extra dict)."""
    if looks_html(text, ctype):
        raise EtlError("extract", "received HTML (a web page), not data",
                       "Supply a CSV or JSON file, a direct data URL, or paste the rows.")
    s = text.lstrip()
    must_be_json = hint_ext == ".json" or "json" in ctype.lower()
    json_err = None
    if hint_ext not in (".csv", ".tsv", ".txt") and s[:1] in "{[" or must_be_json:
        try:
            obj = json.loads(text)
            rows, path, others = json_rows(obj, records)
            extra = {"records_path": path, "other_candidates": others, "obj": obj}
            if isinstance(obj, dict) and rows and path and not path.startswith("(") and (obj.get("error") or obj.get("errors")):
                extra["partial_error"] = redact(scalar_str(obj.get("error") or obj.get("errors"))[:120])
            if isinstance(obj, dict) and rows and path and not path.startswith("(") and isinstance(get_path(obj, path), dict):
                rest = [k for k in obj if k != path.split(".")[0]]
                if rest:
                    extra["notes"] = [{"action": "other_top_level_fields_not_loaded", "column": None, "count": len(rest), "examples": rest[:5]}]
            return rows_to_frame(rows) if rows else pd.DataFrame(), "json", extra
        except json.JSONDecodeError as e:
            json_err = e
    if hint_ext in (".jsonl", ".ndjson") or s[:1] == "{":
        try:
            objs = [json.loads(l) for l in text.splitlines() if l.strip()]
            rows, path, others = json_rows(objs, records)
            return rows_to_frame(rows), "jsonl", {"records_path": path, "other_candidates": others}
        except json.JSONDecodeError:
            pass
    if json_err is not None and must_be_json:
        raise EtlError("extract", f"the source is labelled JSON but is not valid JSON (line {json_err.lineno}, column {json_err.colno}: {json_err.msg})",
                       "Fix the JSON, or convert the source to CSV and rerun.")
    rows, fmt, notes = text_table(text)
    df, n2 = table_frame(rows)
    return df, "delimited:" + fmt, {"notes": notes + n2}


def read_excel(path):
    try:
        import openpyxl
    except ImportError:
        raise EtlError("extract", "reading .xlsx needs the openpyxl package, which is not installed",
                       "Install openpyxl (pip install openpyxl) or export the sheet to CSV.")
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    for ws in wb.worksheets:
        rows = [["" if c is None else str(c) for c in r] for r in ws.iter_rows(values_only=True)]
        rows = [r for r in rows if any(c.strip() for c in r)]
        if rows:
            w = max(len(r) for r in rows)
            rows = [r + [""] * (w - len(r)) for r in rows]
            df, notes = table_frame(rows)
            return df, {"notes": notes, "other_sheets": [x.title for x in wb.worksheets if x is not ws]}
    raise EtlError("extract", "the workbook has no data", "Supply a different file.", 4)


def next_link(hdrs, obj, base):
    link = hdrs.get("Link", "") if hdrs else ""
    m = re.search(r'<([^>]+)>\s*;\s*rel="?next"?', link)
    cand = m.group(1) if m else None
    if cand is None and isinstance(obj, dict):
        for v in (obj.get("next"), obj.get("next_url"), (obj.get("links") or {}).get("next") if isinstance(obj.get("links"), dict) else None,
                  (obj.get("paging") or {}).get("next") if isinstance(obj.get("paging"), dict) else None):
            if isinstance(v, str) and re.match(r"(https?://|/|\?)", v):
                cand = v
                break
    return urllib.parse.urljoin(base, cand) if cand else None


def extract(args, headers, params):
    src = args.source
    meta = {"format": "", "encoding": "", "pages": 1, "records_path": None, "other_candidates": [],
            "possibly_incomplete": False, "reason": None}
    notes = []
    if re.match(r"https?://", src, re.I):
        p = urllib.parse.urlsplit(src)
        if params:
            q = urllib.parse.parse_qsl(p.query, keep_blank_values=True) + list(params.items())
            src = urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(q), ""))
        host = urllib.parse.urlsplit(src).netloc
        url, seen, frames, total, reasons = src, set(), [], None, []
        while url:
            seen.add(url)
            status, hdrs, body = http_get(url, headers, set(params))
            text, enc = decode(body)
            meta["encoding"] = enc
            ctype = hdrs.get("Content-Type", "")
            df, fmt, extra = parse_payload(text, "", args.records, ctype)
            meta["format"] = fmt
            if extra.get("records_path") is not None and meta["records_path"] is None:
                meta["records_path"] = extra["records_path"]
                meta["other_candidates"] = extra.get("other_candidates", [])
                if not args.records and extra["records_path"] and not extra["records_path"].startswith("("):
                    args.records = extra["records_path"]
            notes += extra.get("notes", [])
            if extra.get("partial_error"):
                reasons.append("the response also contained an error field: " + extra["partial_error"])
            frames.append(df)
            obj = extra.get("obj")
            if isinstance(obj, dict):
                if len(frames) == 1:
                    for k in ("total", "total_count", "count"):
                        if isinstance(obj.get(k), (int, float)) and not isinstance(obj.get(k), bool):
                            total = obj[k]
                            break
                if obj.get("has_more") is True:
                    reasons.append("the response says has_more is true")
                for k in ("next_cursor", "nextCursor", "next_page_token", "nextPageToken", "next_token", "cursor", "continuation"):
                    if obj.get(k):
                        reasons.append(f"a '{k}' value was returned but cursor paging is not followed")
                        break
            nxt = next_link(hdrs, obj, url)
            if nxt and urllib.parse.urlsplit(nxt).netloc == host:
                if nxt in seen:
                    break
                if len(frames) >= args.max_pages:
                    reasons.append(f"stopped at the {args.max_pages}-page limit")
                    break
                url = nxt
            else:
                if nxt:
                    reasons.append("a next page on a different host was not followed")
                break
        df = pd.concat(frames, ignore_index=True).fillna("") if len(frames) > 1 else frames[0]
        meta["pages"] = len(frames)
        if total is not None and total > len(df):
            reasons.append(f"the source reports total {int(total)} but {len(df)} records were received")
        if reasons:
            meta["possibly_incomplete"], meta["reason"] = True, "; ".join(dict.fromkeys(reasons))
    else:
        if not os.path.isfile(src):
            raise EtlError("extract", f"file not found: {src}", "Check the path.")
        if os.path.getsize(src) > MAX_BYTES:
            raise EtlError("extract", "file is larger than 500 MB", "Supply a subset.")
        ext = os.path.splitext(src)[1].lower()
        if ext in (".xlsx", ".xls", ".xlsm"):
            df, extra = read_excel(src)
            meta["format"], meta["encoding"] = "xlsx", "n/a"
            notes += extra["notes"]
            if extra["other_sheets"]:
                notes.append({"action": "other_sheets_ignored", "column": None, "count": len(extra["other_sheets"]),
                              "examples": extra["other_sheets"][:5]})
        else:
            with open(src, "rb") as f:
                text, enc = decode(f.read())
            meta["encoding"] = enc
            df, fmt, extra = parse_payload(text, ext, args.records)
            meta["format"] = fmt
            if extra.get("partial_error"):
                meta["possibly_incomplete"] = True
                meta["reason"] = "the file also contained an error field: " + extra["partial_error"]
            meta["records_path"] = extra.get("records_path")
            meta["other_candidates"] = extra.get("other_candidates", [])
            notes += extra.get("notes", [])
    if len(df) == 0 or len(df.columns) == 0:
        raise EtlError("extract", "no data rows were found", "Supply a source that contains rows.", 4)
    return df, meta, notes


# ---------------------------------------------------------------- clean helpers
MISSING = {"", "na", "n/a", "null", "none", "nan", "-", "--"}
ID_LAST = {"id", "uuid", "guid", "key", "code"}
ID_ANY = {"zip", "postal", "phone", "sku"}
CURRENCY = "$€£¥₹"
SENS_RE = re.compile(r"(^|[^a-z])(e_?mail|phone|ssn|address|birth|dob)|(first|last|full)[ _]?name", re.I)
MONTHS = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", re.I)


def leaf(name):
    return name.split(".")[-1]


def name_tokens(name):
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", leaf(name))
    return [t.lower() for t in re.split(r"[^A-Za-z0-9]+", s) if t]


def is_name_id(name):
    t = name_tokens(name)
    return bool(t) and (t[-1] in ID_LAST or any(x in ID_ANY for x in t))


def examples(vals, n=5):
    return [str(v) for v in list(vals)[:n]]


def parse_dates(uniq, hint, dayfirst):
    """Map each unique string to a naive datetime (UTC when the source had a zone) or None.
    Returns (map, assumption, zone per string: UTC or unspecified)."""
    iso = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?\s*(Z|[+-]\d{2}:?\d{2})?$")
    ym = re.compile(r"^(\d{4})-(\d{2})$")
    ymd = re.compile(r"^(\d{4})[/.](\d{1,2})[/.](\d{1,2})$")
    dmy = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?$")
    d_has = any(dmy.match(u) and int(dmy.match(u).group(1)) > 12 for u in uniq)
    m_has = any(dmy.match(u) and int(dmy.match(u).group(2)) > 12 for u in uniq)
    assumption = None
    amb = any(dmy.match(u) for u in uniq)
    if d_has and not m_has:
        day_first = True
    elif m_has and not d_has:
        day_first = False
    else:
        day_first = bool(dayfirst)
        if amb:
            assumption = "day/month order could not be determined from the values; assumed " + ("day first" if day_first else "month first")
    out, zones = {}, {}
    for u in uniq:
        v = None
        z = "unspecified"
        try:
            if iso.match(u):
                d = dt.datetime.fromisoformat(u.replace(" Z", "Z").strip())
                if d.tzinfo:
                    z = "UTC"
                v = d.astimezone(dt.timezone.utc).replace(tzinfo=None) if d.tzinfo else d
            elif ym.match(u):
                g = ym.match(u).groups()
                v = dt.datetime(int(g[0]), int(g[1]), 1)
            elif ymd.match(u):
                g = [int(x) for x in ymd.match(u).groups()]
                v = dt.datetime(g[0], g[1], g[2])
            elif dmy.match(u):
                g = dmy.match(u).groups()
                a, b, y = int(g[0]), int(g[1]), int(g[2])
                if y < 100:
                    y += 2000 if y < 70 else 1900
                day, mon = (a, b) if day_first else (b, a)
                v = dt.datetime(y, mon, day, int(g[3] or 0), int(g[4] or 0), int(g[5] or 0))
            elif hint and re.match(r"^\d{9,10}$", u):
                v = dt.datetime.fromtimestamp(int(u), dt.timezone.utc).replace(tzinfo=None)
                z = "UTC"
            elif hint and re.match(r"^\d{12,13}$", u):
                v = dt.datetime.fromtimestamp(int(u) / 1000, dt.timezone.utc).replace(tzinfo=None)
                z = "UTC"
            elif MONTHS.search(u) and re.search(r"\d", u) and len(u) <= 40:
                t = pd.Timestamp(u)
                if t.tzinfo:
                    z = "UTC"
                v = (t.tz_convert("UTC").tz_localize(None) if t.tzinfo else t).to_pydatetime()
        except Exception:
            v = None
        out[u] = v
        zones[u] = z
    return out, assumption, zones


def parse_numbers(uniq):
    """Return (map unique->float|None, unit, mixed_currency)."""
    syms = set()
    for u in uniq:
        for ch in CURRENCY:
            if ch in u:
                syms.add(ch)
    if len(syms) >= 2:
        return {}, None, True
    has_pct = any(u.endswith("%") for u in uniq)
    stripped = {}
    for u in uniq:
        s = u.strip()
        neg = False
        m = re.match(r"^\((.*)\)$", s)
        if m:
            s, neg = m.group(1).strip(), True
        s = s.replace("%", "")
        for ch in CURRENCY:
            s = s.replace(ch, "")
        s = s.strip()
        if s.startswith("-"):
            neg, s = not neg if m else True, s[1:].strip()
        stripped[u] = (s, neg)
    with_comma = [s for s, _ in stripped.values() if "," in s]
    dec_comma = bool(with_comma) and all(re.match(r"^\d{1,3}(\.\d{3})*,\d{1,2}$", s) for s in with_comma)
    out = {}
    for u, (s, neg) in stripped.items():
        v = None
        if dec_comma:
            s = s.replace(".", "").replace(",", ".")
        elif "," in s:
            s = s if re.match(r"^\d{1,3}(,\d{3})+(\.\d+)?$", s) else "x"
            s = s.replace(",", "")
        if re.match(r"^[+]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$", s):
            v = float(s)
            v = -v if neg else v
        out[u] = v
    unit = (next(iter(syms)) if syms else ("%" if has_pct else None))
    return out, unit, False


def fmt_ts(ts, style):
    return ts.strftime({"d": "%Y-%m-%d", "m": "%Y-%m-%d %H:%M", "s": "%Y-%m-%d %H:%M:%S"}[style])


def ts_style(series):
    s = series.dropna()
    if len(s) == 0 or ((s.dt.hour == 0) & (s.dt.minute == 0) & (s.dt.second == 0)).all():
        return "d"
    return "m" if (s.dt.second == 0).all() else "s"


def clean(df, args, meta):
    log = []

    def note(action, column, count, ex=()):
        if count:
            log.append({"action": action, "column": column, "count": int(count), "examples": [str(e) for e in list(ex)[:5]]})

    quality, limits = [], []
    rows_raw = len(df)
    sens = [c for c in df.columns if SENS_RE.search(leaf(c)) or
            (len(df) and (df[c].astype(str).str.contains("@", regex=False).mean() > 0.5))]

    def mask(col, vals):
        return ["***"] * len(list(vals)) if col in sens else list(vals)

    # 1 trim and missing tokens
    for c in df.columns:
        t = df[c].str.strip()
        ch = (t != df[c]).sum()
        df[c] = t
        note("trim_whitespace", c, ch)
        tok = t.str.lower().isin(MISSING) & (t != "")
        note("missing_tokens_to_empty", c, tok.sum(), mask(c, t[tok].unique()))
        df[c] = t.where(~t.str.lower().isin(MISSING), "")
    rown = np.arange(1, len(df) + 1)
    # 2 total row
    last = df.iloc[-1]
    first_cell = next((v for v in last if v != ""), "")
    if len(df) > 1 and first_cell.lower() in ("total", "grand total", "sum"):
        note("removed_total_row", None, 1, [f"row {rown[-1]}"])
        df, rown = df.iloc[:-1].reset_index(drop=True), rown[:-1]
    # 3 identifiers
    name_ids = [c for c in df.columns if is_name_id(c)]
    id_cols = set(name_ids)
    for c in df.columns:
        nm = df[c][df[c] != ""]
        if any(re.match(r"^0\d+$", v) for v in nm.unique()):
            id_cols.add(c)
    c0 = df.columns[0]
    nm0 = df[c0]
    if len(df) > 1 and nm0.str.match(r"^\d+$").all() and nm0.nunique() == len(nm0):
        v = nm0.astype(np.int64).to_numpy()
        if (np.diff(v) == 1).all():
            id_cols.add(c0)
    dups = df.duplicated(keep="first")
    if dups.any():
        if name_ids:
            note("removed_duplicate_rows", None, dups.sum(), [f"row {r}" for r in rown[dups.to_numpy()]])
            keep = ~dups.to_numpy()
            df, rown = df[keep].reset_index(drop=True), rown[keep]
        else:
            quality.append({"type": "duplicate_rows_kept", "count": int(dups.sum()),
                            "examples": [f"row {r}" for r in rown[dups.to_numpy()][:5]]})
    n = len(df)
    cols, cl, roles = [], {}, {}
    date_assumption = None
    date_zones = {}
    for c in df.columns:
        s = df[c]
        nm = s[s != ""]
        uniq = list(nm.unique())
        role, unit = None, None
        if c in id_cols:
            role, series = "identifier", s
        else:
            series = None
            hint = bool(re.search(r"date|time|timestamp|created|updated|_at$", leaf(c), re.I))
            if len(nm):
                dm, asm, zmap = parse_dates(uniq, hint, args.dayfirst)
                ok = nm.map(lambda x: dm.get(x) is not None)
                if ok.mean() >= 0.9:
                    role = "date"
                    zs = {zmap[x] for x in nm[ok]}
                    date_zones[c] = "mixed" if len(zs) > 1 else (next(iter(zs)) if zs else None)
                    series = pd.to_datetime(pd.Series([dm.get(x) if x else None for x in s]))
                    series.index = s.index
                    bad = nm[~ok]
                    note("unparsed_dates_to_missing", c, len(bad), mask(c, bad.unique()))
                    if asm:
                        date_assumption = asm
                        note("date_order_assumed", c, 1, [asm])
            if role is None and len(nm):
                nmap, unit, mixed = parse_numbers(uniq)
                if mixed:
                    quality.append({"type": "mixed_currency", "column": c, "count": len(nm)})
                elif nmap:
                    ok = nm.map(lambda x: nmap.get(x) is not None)
                    if ok.mean() >= 0.9:
                        role = "number"
                        series = pd.Series([nmap.get(x) if x else np.nan for x in s], index=s.index, dtype=float)
                        series = series.astype(float)
                        bad = nm[~ok]
                        note("unparsed_numbers_to_missing", c, len(bad), mask(c, bad.unique()))
                        if bad.size:
                            note("unparsed_rows", c, len(bad), [f"row {rown[i]}" for i in bad.index[:5]])
                        vals = series.dropna()
                        sent = vals.isin([-999, -9999, -99999])
                        if sent.any() and (vals[~sent] >= 0).all():
                            note("sentinel_to_missing", c, sent.sum(), vals[sent].unique())
                            series = series.where(~series.isin([-999, -9999, -99999]), np.nan)
                        if unit:
                            note("unit_detected", c, 1, [unit])
            if role is None:
                role = "category" if (len(nm) and nm.nunique() <= 50 and nm.nunique() <= n / 2) else "text"
                series = s
        cl[c], roles[c] = series, role
        miss = int(series.isna().sum()) if role in ("number", "date") else int((series == "").sum())
        distinct = int(series.nunique()) if role in ("number", "date") else int(series[series != ""].nunique())
        cols.append({"name": c, "role": role, "missing": miss, "distinct": distinct, "unit": unit, "stats": {}})
    # year column as date
    if not any(r == "date" for r in roles.values()):
        for c in df.columns:
            if leaf(c).lower() == "year" and roles[c] == "number":
                v = cl[c].dropna()
                if len(v) and (v == v.round()).all() and v.between(1900, 2100).all():
                    cl[c] = pd.to_datetime(cl[c].map(lambda y: dt.datetime(int(y), 1, 1) if pd.notna(y) else None))
                    roles[c] = "date"
                    for d in cols:
                        if d["name"] == c:
                            d["role"] = "date"
                    note("year_column_as_date", c, 1)
                    break
    # sensitive masks, stats, quality
    now = pd.Timestamp.now()
    for d in cols:
        c, role = d["name"], d["role"]
        s = cl[c]
        if c in sens:
            d["stats"] = {}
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
            v = s.dropna()
            if len(v):
                st = ts_style(v)
                d["stats"] = {"min": fmt_ts(v.min(), st), "max": fmt_ts(v.max(), st)}
                fut = v[v > now]
                if len(fut):
                    quality.append({"type": "future_dates", "column": c, "count": int(len(fut))})
                if (v == pd.Timestamp("1970-01-01")).any():
                    quality.append({"type": "epoch_zero_dates", "column": c, "count": int((v == pd.Timestamp("1970-01-01")).sum())})
        if n and d["missing"] / n > 0.2:
            quality.append({"type": "mostly_missing", "column": c, "missing": d["missing"], "of": n})
        if d["distinct"] <= 1 and n > 1:
            quality.append({"type": "constant_column", "column": c})
        if role in ("category", "text"):
            v = s[s != ""]
            norm = v.str.lower().str.replace(r"\s+", " ", regex=True)
            g = pd.DataFrame({"n": norm, "o": v}).groupby("n")["o"].nunique()
            variants = g[g > 1]
            if len(variants):
                quality.append({"type": "label_variants", "column": c, "examples": [str(x) for x in variants.index[:5]]})
    return cl, roles, cols, rown, log, quality, limits, rows_raw, sens, id_cols, date_zones


# ---------------------------------------------------------------- analysis
PERIODS = [("hour", 3600), ("day", 86400), ("week", 7 * 86400), ("month", 31 * 86400), ("quarter", 92 * 86400), ("year", 366 * 86400)]
EPOCH = pd.Timestamp("1970-01-01")


def period_index(ts, per):
    if per == "hour":
        return ((ts - EPOCH) // pd.Timedelta(hours=1)).to_numpy().astype(np.int64)
    if per == "day":
        return ((ts - EPOCH) // pd.Timedelta(days=1)).to_numpy().astype(np.int64)
    if per == "week":
        return ((ts - pd.Timestamp("1970-01-05")) // pd.Timedelta(days=7)).to_numpy().astype(np.int64)
    if per == "month":
        return (ts.dt.year * 12 + ts.dt.month - 1).to_numpy().astype(np.int64)
    if per == "quarter":
        return (ts.dt.year * 4 + (ts.dt.month - 1) // 3).to_numpy().astype(np.int64)
    return ts.dt.year.to_numpy().astype(np.int64)


def period_start(i, per):
    i = int(i)
    if per == "hour":
        return EPOCH + pd.Timedelta(hours=i)
    if per == "day":
        return EPOCH + pd.Timedelta(days=i)
    if per == "week":
        return pd.Timestamp("1970-01-05") + pd.Timedelta(days=7 * i)
    if per == "month":
        return pd.Timestamp(year=i // 12, month=i % 12 + 1, day=1)
    if per == "quarter":
        return pd.Timestamp(year=i // 4, month=(i % 4) * 3 + 1, day=1)
    return pd.Timestamp(year=i, month=1, day=1)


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


def num(x, nd=6):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return None
    return round(float(x), nd)


def analyze(cl, roles, cols, rown, id_cols, sens, quality, limits, rows_clean, date_zones=None):
    res = {"time": {"column": None, "start": None, "end": None, "period": None, "periods": 0, "excluded_periods": [], "zone": None},
           "trends": [], "weekday_patterns": [], "outliers": [], "heavy_tail": [], "relationships": [],
           "tests_run": {"trend_series": 0, "correlation_pairs": 0}}
    n = rows_clean
    numcols = [c for c in cl if roles[c] == "number" and c not in sens]
    small = n < 8
    for c in cl:
        if roles[c] == "number" and c in sens:
            limits.append(f"{c}: treated as sensitive, so it was not analyzed")
    if small:
        limits.append(f"only {n} rows, so only descriptive statistics are given; no trend or outlier tests were run")
    idcol = next((c for c in cl if roles[c] == "identifier"), None)
    # time
    datecols = [c for c in cl if roles[c] == "date"]
    tcol = None
    if datecols:
        tcol = min(datecols, key=lambda c: (int(cl[c].isna().sum()), datecols.index(c)))
        res["time"]["column"] = tcol
        if len(datecols) > 1:
            limits.append("other date columns not used as the time axis: " + ", ".join(c for c in datecols if c != tcol))
        v = cl[tcol].dropna()
        if len(v):
            st = ts_style(v)
            res["time"]["start"], res["time"]["end"] = fmt_ts(v.min(), st), fmt_ts(v.max(), st)
            if st != "d":
                res["time"]["zone"] = (date_zones or {}).get(tcol)
    else:
        limits.append("no time column, so trends were not tested")
    series_info = {}  # series name -> dict
    fits = {}
    ctx = None
    if tcol and not small:
        ts = cl[tcol]
        valid = ts.notna().to_numpy()
        tv = ts[valid]
        secs = ((tv - EPOCH).dt.total_seconds()).to_numpy()
        u = np.unique(secs)
        if len(u) < 2:
            limits.append("fewer than 2 distinct timestamps, so trends were not tested")
        else:
            gap = float(np.median(np.diff(u)))
            chosen = None
            for per, ln in PERIODS:
                if ln >= gap:
                    idx_all = period_index(tv, per)
                    if idx_all.max() - idx_all.min() + 1 <= 120:
                        chosen = (per, idx_all)
                        break
            if chosen is None:
                limits.append("no period length gives 120 or fewer periods, so trends were not tested")
            else:
                per, idx_v = chosen
                idx = np.full(n, np.iinfo(np.int64).min, dtype=np.int64)
                idx[valid] = idx_v
                lo, hi = int(idx_v.min()), int(idx_v.max())
                excl = set()
                p_hi_s = (period_start(hi, per) - EPOCH).total_seconds()
                p_hi_e = (period_start(hi + 1, per) - EPOCH).total_seconds()
                p_lo_s = (period_start(lo, per) - EPOCH).total_seconds()
                p_lo_e = (period_start(lo + 1, per) - EPOCH).total_seconds()
                if p_hi_e - (secs.max() + gap) > 0.05 * (p_hi_e - p_hi_s):
                    excl.add(hi)
                    res["time"]["excluded_periods"].append({"which": "last", "period": fmt_ts(period_start(hi, per), "d")})
                if (secs.min() - gap) - p_lo_s > 0.05 * (p_lo_e - p_lo_s):
                    excl.add(lo)
                    res["time"]["excluded_periods"].append({"which": "first", "period": fmt_ts(period_start(lo, per), "d")})
                res["time"]["period"] = per
                res["time"]["periods"] = hi - lo + 1 - len(excl)
                ctx = {"per": per, "idx": idx, "valid": valid, "lo": lo, "hi": hi, "excl": excl}
                rows_per = pd.Series(idx[valid]).value_counts()
                one_per = rows_per.max() == 1
                cands = []
                if not one_per:
                    cands.append(("row count", None, rows_per.sort_index()))
                for c in numcols:
                    d = pd.DataFrame({"i": idx[valid], "v": cl[c].to_numpy()[valid]}).dropna()
                    if d.empty:
                        continue
                    if one_per:
                        cands.append((c, c, d.groupby("i")["v"].first()))
                    else:
                        cands.append((f"{c} (sum)", c, d.groupby("i")["v"].sum()))
                        cands.append((f"{c} (mean)", c, d.groupby("i")["v"].mean()))
                ctx["one_per"] = bool(one_per)
                for name, col, ser in cands:
                    ser = ser[[i not in excl for i in ser.index]]
                    if len(ser) < 8:
                        limits.append(f"{name}: only {len(ser)} periods, so trends were not tested")
                        continue
                    res["tests_run"]["trend_series"] += 1
                    x = (ser.index.to_numpy() - lo).astype(float)
                    y = ser.to_numpy(float)
                    slope, icpt = theil_sen(x, y)
                    p = mann_kendall_p(y)
                    resid = y - (icpt + slope * x)
                    ac = float(np.corrcoef(resid[:-1], resid[1:])[0, 1]) if np.std(resid[:-1]) > 0 and np.std(resid[1:]) > 0 else 0.0
                    sf, ef = icpt + slope * x[0], icpt + slope * x[-1]
                    big = abs(ef - sf) >= 0.1 * abs(float(np.median(y)))
                    wp = None
                    if per == "day" and (ser.index.max() - ser.index.min() + 1) >= 28:
                        lowc, highc = np.percentile(resid, [5, 95])
                        rc = np.clip(resid, lowc, highc)
                        wd = np.array([period_start(i, per).weekday() for i in ser.index])
                        ve = eta_sq(rc, wd)
                        if ve >= 0.5:
                            med = {int(w): float(np.median(resid[wd == w])) for w in np.unique(wd)}
                            wp = {"series": name, "variance_explained": num(ve, 3), "median_residual_by_weekday": {str(k): num(v) for k, v in med.items()}}
                            res["weekday_patterns"].append(wp)
                    fits[name] = {"slope": slope, "icpt": icpt, "wp": wp}
                    if p < 0.01 and big and slope != 0:
                        res["trends"].append({"series": name, "direction": "up" if slope > 0 else "down", "start_fit": num(sf), "end_fit": num(ef),
                                              "change_pct": num((ef - sf) / abs(sf) * 100) if sf != 0 else None,
                                              "slope_per_period": num(slope), "periods": int(len(ser)), "p_value": float(f"{p:.3g}"),
                                              "autocorrelated": bool(ac > 0.5)})
                        fits[name]["trend"] = True
    # outliers
    out_all, heavy = [], []
    tstyle = ts_style(cl[tcol].dropna()) if tcol and cl[tcol].notna().any() else "d"
    if not small:
        cats = [c for c in cl if roles[c] == "category" and c not in sens]
        for c in numcols:
            v = cl[c].to_numpy(float)
            ok = ~np.isnan(v)
            if ok.sum() < 8:
                if ok.sum() > 0:
                    limits.append(f"{c}: only {int(ok.sum())} usable values, so outliers were not tested")
                continue
            exp = np.full(n, np.nan)
            d = np.full(n, np.nan)
            gb = None
            logscale = False
            f = fits.get(c) if ctx and ctx["one_per"] else None
            if f and f.get("trend") and ctx:
                m = ok & ctx["valid"]
                x = (ctx["idx"] - ctx["lo"]).astype(float)
                e = f["icpt"] + f["slope"] * x
                if f["wp"]:
                    med = {int(k): val for k, val in f["wp"]["median_residual_by_weekday"].items()}
                    e = e + np.array([med.get(period_start(i, ctx["per"]).weekday(), 0.0) if ok_ else 0.0
                                      for i, ok_ in zip(ctx["idx"], ctx["valid"])])
                exp[m] = e[m]
                d[m] = v[m] - e[m]
                units = [(m, None)]
            else:
                best, bscore = None, 0.5
                for g in cats:
                    gs = cl[g].to_numpy()
                    m = ok & (gs != "")
                    lv, cnt = np.unique(gs[m], return_counts=True)
                    if 2 <= len(lv) <= 20 and cnt.min() >= 8:
                        rk = pd.Series(v[m]).rank().to_numpy()
                        es = eta_sq(rk, gs[m])
                        if es >= bscore:
                            best, bscore = g, es
                if best:
                    gs = cl[best].to_numpy()
                    gb = best
                    units = []
                    for lvl in np.unique(gs[ok & (gs != "")]):
                        m = ok & (gs == lvl)
                        base = float(np.median(v[m]))
                        exp[m] = base
                        d[m] = v[m] - base
                        units.append((m, str(lvl)))
                else:
                    vv = v[ok]
                    p10, med, p90 = np.percentile(vv, [10, 50, 90])
                    logscale = bool((vv > 0).all() and (p90 - med) > 2 * (med - p10))
                    if logscale:
                        lm = float(np.median(np.log(vv)))
                        exp[ok] = math.exp(lm)
                        d[ok] = np.log(v[ok]) - lm
                    else:
                        exp[ok] = med
                        d[ok] = v[ok] - med
                    units = [(ok, None)]
            # rounding noise: deviations far below the column's scale count as zero
            tol = 1e-9 * (1.0 if logscale else float(np.nanmax(np.abs(v))))
            d[np.abs(d) < tol] = 0.0
            scales = np.full(n, np.nan)
            for m, _ in units:
                if m.sum():
                    scales[m] = robust_scale(d[m])
            good = ~np.isnan(d)
            if good.sum() < 8:
                limits.append(f"{c}: only {int(good.sum())} usable values, so outliers were not tested")
                continue
            unscored = False
            for m, lvl in units:
                mm = m & good
                if not mm.any() or scales[mm][0] > 0:
                    continue
                dev = np.where(mm & (d != 0))[0]
                if len(dev) == 0:
                    continue  # constant (or constant within the level): nothing to score
                if len(dev) / mm.sum() <= 0.1:
                    rare = {"type": "rare_values", "column": c, "common_value": num(exp[mm][0]),
                            "rows": [int(rown[i]) for i in dev[:5]]}
                    if lvl is not None:
                        rare["group"] = f"{gb}={lvl}"
                    quality.append(rare)
                else:
                    unscored = True
            if unscored:
                limits.append(f"{c}: no measurable spread, so outliers were not scored")
            with np.errstate(divide="ignore", invalid="ignore"):
                score = np.where(scales > 0, np.abs(d) / scales, 0.0)
            flagged = np.where(good & (score > 3.5))[0]
            entries = []
            for i in flagged:
                tval = None
                if tcol and pd.notna(cl[tcol].iloc[i]):
                    tval = fmt_ts(cl[tcol].iloc[i], tstyle)
                oid = None
                if idcol and idcol not in sens:
                    oid = str(cl[idcol].iloc[i])
                ex = exp[i]
                entries.append({"column": c, "row": int(rown[i]), "id": oid, "time": tval, "value": num(v[i]), "expected": num(ex),
                                "ratio": num(v[i] / ex) if ex else None, "score": num(score[i], 3), "grouped_by": gb})
            entries.sort(key=lambda e: -e["score"])
            if len(flagged) > max(3, 0.05 * ok.sum()):
                heavy.append({"column": c, "count": int(len(flagged)), "of": int(ok.sum()), "top": entries[:3]})
            else:
                out_all += entries
        out_all.sort(key=lambda e: -e["score"])
        res["outliers"], res["heavy_tail"] = out_all[:10], heavy
        # relationships
        ranked = {c: pd.Series(cl[c]).rank() for c in numcols}
        pairs = []
        tested = 0
        for a in range(len(numcols)):
            for b in range(a + 1, len(numcols)):
                x, y = cl[numcols[a]], cl[numcols[b]]
                m = x.notna() & y.notna()
                if m.sum() >= 20:
                    tested += 1
                    with np.errstate(all="ignore"):
                        r = pd.Series(x[m]).rank().corr(pd.Series(y[m]).rank())
                    if pd.notna(r) and abs(r) >= 0.7:
                        pairs.append({"a": numcols[a], "b": numcols[b], "spearman": num(r, 3), "rows": int(m.sum())})
        pairs.sort(key=lambda p: -abs(p["spearman"]))
        res["relationships"], res["tests_run"]["correlation_pairs"] = pairs[:3], tested
    return res


# ---------------------------------------------------------------- output
def sanitize(o):
    if isinstance(o, dict):
        return {str(k): sanitize(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [sanitize(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        return None if not math.isfinite(float(o)) else float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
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


def run(args):
    headers = resolve_pairs(args.header, "--header")
    params = resolve_pairs(args.param, "--param")
    df, meta, notes = extract(args, headers, params)
    cl, roles, cols, rown, log, quality, limits, rows_raw, sens, id_cols, date_zones = clean(df, args, meta)
    rows_clean = len(rown)
    if meta["possibly_incomplete"]:
        limits.append("the data may be incomplete: " + meta["reason"])
    res = analyze(cl, roles, cols, rown, id_cols, sens, quality, limits, rows_clean, date_zones)
    if len(cols) > 60:
        limits.append(f"{len(cols) - 60} columns beyond the first 60 are not detailed")
    out_dir = args.out or os.path.join("etl-output", f"{source_slug(args.source)}-{time.strftime('%Y%m%d-%H%M%S')}")
    out_dir = unique_dir(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    frame = pd.DataFrame({c: cl[c] for c in cl})
    for c in frame.columns:
        if roles[c] == "date":
            st = ts_style(frame[c])
            zone = date_zones.get(c)
            fmt = "%Y-%m-%d" if st == "d" else ("%Y-%m-%dT%H:%M:%SZ" if zone == "UTC" else "%Y-%m-%dT%H:%M:%S")
            if st != "d" and zone == "mixed":
                limits.append(f"{c}: some times had a zone (converted to UTC) and some did not, so no zone is stated in clean.csv")
            frame[c] = frame[c].dt.strftime(fmt).fillna("")
    frame.to_csv(os.path.join(out_dir, "clean.csv"), index=False, encoding="utf-8", float_format="%.15g")
    findings = {"source": redact_source(args.source), "output_dir": os.path.abspath(out_dir), "rows_raw": rows_raw, "rows_clean": rows_clean,
                "extract": meta, "columns": cols[:60], "cleaning": notes + log, "quality": quality, "sensitive_columns": sens,
                "time": res["time"], "trends": res["trends"], "weekday_patterns": res["weekday_patterns"], "outliers": res["outliers"],
                "heavy_tail": res["heavy_tail"], "relationships": res["relationships"], "tests_run": res["tests_run"], "limits": limits}
    text = redact(json.dumps(sanitize(findings), ensure_ascii=False, indent=2, allow_nan=False))
    with open(os.path.join(out_dir, "findings.json"), "w", encoding="utf-8") as f:
        f.write(text)
    print(f"Output folder: {os.path.abspath(out_dir)}")
    print(f"Rows: {rows_raw} raw, {rows_clean} clean")
    print(f"Trends: {len(res['trends'])}; outliers: {len(res['outliers'])}; heavy-tail columns: {len(res['heavy_tail'])}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Extract, clean and analyze a dataset; writes clean.csv and findings.json.")
    ap.add_argument("source", help="http(s) URL or local file path")
    ap.add_argument("--header", action="append", default=[], help="NAME=VALUE request header (VALUE may be env:VAR)")
    ap.add_argument("--param", action="append", default=[], help="NAME=VALUE query parameter (VALUE may be env:VAR)")
    ap.add_argument("--records", help="dot path to the list of records in JSON")
    ap.add_argument("--dayfirst", action="store_true", help="assume day before month when ambiguous")
    ap.add_argument("--max-pages", type=int, default=50)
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
