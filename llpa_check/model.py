"""Load and validate a matrix file and a loans file. Every problem raises InputError (exit 2). No floats."""
import json
from datetime import date
from decimal import Decimal, getcontext
from typing import Any, Callable, Dict, List, Optional, Tuple

getcontext().prec = 80
DIGITS = "0123456789"
GRIDS = ("purchase", "lcor", "cashout", "min_mi")
GROUPS = ("purchase_lcor", "cashout")
ATTRIBUTES = ("investment", "second_home", "condo", "manufactured", "arm", "sub_financing", "high_balance", "multi_unit")
PURPOSES = ("purchase", "lcor", "cashout", "student_cashout")
OCCUPANCIES = ("principal", "second_home", "investment")
CONDOS = ("none", "attached", "detached", "coop")
MANUFACTURED = ("none", "mh", "mh_advantage")
SUBS = ("none", "closed_end", "heloc_drawn", "community_seconds")


class InputError(Exception):
    pass


class Bucket:
    def __init__(self, bid: str, lo: Decimal, hi: Decimal, lo_incl: bool, hi_incl: bool) -> None:
        self.id, self.lo, self.hi, self.lo_incl, self.hi_incl = bid, lo, hi, lo_incl, hi_incl

    def contains(self, v: int) -> bool:
        x = Decimal(v)
        return (x > self.lo or (self.lo_incl and x == self.lo)) and (x < self.hi or (self.hi_incl and x == self.hi))


class Grid:
    def __init__(self, columns: List[str], rows: Dict[str, List[Optional[Decimal]]], ltv_max: int) -> None:
        self.columns, self.rows, self.ltv_max = columns, rows, ltv_max


class Credit:
    def __init__(self, cid: str, amount: Decimal, requires: List[str], whole_until: date, mbs_until: date) -> None:
        self.id, self.amount, self.requires, self.whole_until, self.mbs_until = cid, amount, requires, whole_until, mbs_until


class Matrix:
    def __init__(self) -> None:
        self.as_of = date(2000, 1, 1)
        self.ltv: Dict[str, Bucket] = {}
        self.scores: Dict[str, Bucket] = {}
        self.grids: Dict[str, Grid] = {}
        self.term_gt: Dict[str, Optional[int]] = {}
        self.attributes: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self.waivers: List[str] = []
        self.keeps: List[str] = []
        self.credits: List[Credit] = []


class Loan:
    def __init__(self, v: Dict[str, Any]) -> None:
        self.id: str = v["id"]
        self.purpose: str = v["purpose"]
        self.term_years: int = v["term_years"]
        self.arm: bool = v["amortization"] == "arm"
        self.ltv: int = v["delivered_ltv"]
        self.cltv: int = v["delivered_cltv"]
        self.net_ltv: Optional[int] = v["net_ltv"]
        self.scores: List[List[int]] = v["borrower_scores"]
        self.occupancy: str = v["occupancy"]
        self.units: int = v["units"]
        self.condo: str = v["condo"]
        self.manufactured: str = v["manufactured"]
        self.high_balance: bool = v["high_balance"]
        self.sub: str = v["sub_financing"]
        self.flags: List[str] = v["program_flags"]
        self.delivery_type: str = v["delivery"]["type"]
        self.delivery_date: date = v["delivery"]["date"]
        self.balance: Decimal = v["delivery"]["acq_balance"]
        self.stated: Optional[Dict[str, Any]] = v["stated"]


def _obj(v: Any, keys: Tuple[str, ...], where: str) -> Dict[str, Any]:
    if not isinstance(v, dict) or sorted(v) != sorted(keys):
        raise InputError("%s must be an object with exactly the keys %s" % (where, ", ".join(keys)))
    return v


def _dec(v: Any, where: str) -> Decimal:
    body = v[1:] if isinstance(v, str) and v[:1] == "-" else v
    ok = isinstance(body, str) and 0 < len(body) <= 24 and body.count(".") <= 1 and body[0] != "." and body[-1] != "."
    if not ok or any(c not in DIGITS + "." for c in body):
        raise InputError("%s must be a decimal string" % where)
    return Decimal(v)


def _bound(v: Any, where: str) -> Decimal:
    return Decimal(v) if isinstance(v, int) and not isinstance(v, bool) else _dec(v, where)


def _int(v: Any, where: str, low: int, high: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v < low or v > high:
        raise InputError("%s must be an integer from %d to %d" % (where, low, high))
    return v


def _bool(v: Any, where: str) -> bool:
    if not isinstance(v, bool):
        raise InputError("%s must be true or false" % where)
    return v


def _text(v: Any, where: str) -> str:
    if not isinstance(v, str) or not 0 < len(v) <= 40 or any(ord(c) < 33 or ord(c) > 126 for c in v):
        raise InputError("%s must be 1 to 40 printable ASCII characters without spaces" % where)
    return v


def _choice(v: Any, options: Tuple[str, ...], where: str) -> str:
    if not isinstance(v, str) or v not in options:
        raise InputError("%s must be one of %s" % (where, ", ".join(options)))
    return v


def _list(v: Any, where: str, high: int, item: Callable[[Any, str], Any], low: int = 0) -> List[Any]:
    if not isinstance(v, list) or not low <= len(v) <= high:
        raise InputError("%s must be a list of %d to %d items" % (where, low, high))
    return [item(x, where) for x in v]


def _date(v: Any, where: str) -> date:
    if not isinstance(v, str) or len(v) != 10 or v[4] != "-" or v[7] != "-" or any(c not in DIGITS for c in v[:4] + v[5:7] + v[8:]):
        raise InputError("%s must be a date like 2026-10-01" % where)
    try:
        return date(int(v[:4]), int(v[5:7]), int(v[8:]))
    except ValueError:
        raise InputError("%s must be a real date" % where)


def _buckets(v: Any, where: str) -> Dict[str, Bucket]:
    def one(b: Any, w: str) -> Bucket:
        o = _obj(b, ("id", "lo", "hi", "lo_incl", "hi_incl"), w)
        return Bucket(_text(o["id"], w), _bound(o["lo"], w), _bound(o["hi"], w), _bool(o["lo_incl"], w), _bool(o["hi_incl"], w))
    out = {b.id: b for b in _list(v, where, 40, one, 1)}
    if len(out) != len(v):
        raise InputError("%s repeats an id" % where)
    return out


def _grid(g: Any, name: str, m: Matrix) -> Grid:
    w = "grids." + name
    o = _obj(g, ("columns", "rows", "ltv_max"), w)
    cols = _list(o["columns"], w, 40, _text, 1)
    if any(c not in m.ltv for c in cols) or len(set(cols)) != len(cols):
        raise InputError("%s.columns must be distinct ltv bucket ids" % w)
    if not isinstance(o["rows"], dict) or not 1 <= len(o["rows"]) <= 40:
        raise InputError("%s.rows must be an object of 1 to 40 rows" % w)
    rows: Dict[str, List[Optional[Decimal]]] = {}
    for rid, cells in o["rows"].items():
        if rid not in m.scores:
            raise InputError("%s.rows names an unknown score bucket %s" % (w, ascii(rid)))
        rows[rid] = _list(cells, w, len(cols), lambda c, x: None if c is None else _dec(c, x), len(cols))
    return Grid(cols, rows, _int(o["ltv_max"], w, 0, 200))


def _attributes(d: Any, m: Matrix) -> None:
    if not isinstance(d, dict) or any(k not in GROUPS for k in d):
        raise InputError("attributes must be an object keyed by %s" % ", ".join(GROUPS))
    for group, table in d.items():
        if not isinstance(table, dict) or any(k not in ATTRIBUTES for k in table):
            raise InputError("attributes.%s must be an object keyed by attribute codes" % group)
        m.attributes[group] = {}
        for code, rule in table.items():
            w = "attributes.%s.%s" % (group, code)
            if not isinstance(rule, dict) or list(rule) not in (["flat"], ["by_ltv"]):
                raise InputError("%s must be exactly flat or by_ltv" % w)
            if "flat" in rule:
                m.attributes[group][code] = {"flat": _dec(rule["flat"], w)}
            else:
                by = rule["by_ltv"]
                if not isinstance(by, dict) or not by or any(k not in m.ltv for k in by):
                    raise InputError("%s.by_ltv must map ltv bucket ids to decimals" % w)
                m.attributes[group][code] = {"by_ltv": {k: _dec(x, w) for k, x in by.items()}}


def load_matrix(data: Any) -> Matrix:
    d = _obj(data, ("as_of", "ltv_buckets", "score_buckets", "grids", "grid_term_gt", "attributes", "waivers", "waiver_keeps", "credits"), "matrix")
    m = Matrix()
    m.as_of = _date(d["as_of"], "as_of")
    m.ltv = _buckets(d["ltv_buckets"], "ltv_buckets")
    m.scores = _buckets(d["score_buckets"], "score_buckets")
    if not isinstance(d["grids"], dict) or any(k not in GRIDS for k in d["grids"]) or any(k not in d["grids"] for k in GRIDS[:3]):
        raise InputError("grids must be an object with purchase, lcor, cashout and optionally min_mi")
    m.grids = {k: _grid(v, k, m) for k, v in d["grids"].items()}
    if not isinstance(d["grid_term_gt"], dict) or any(k not in GRIDS for k in d["grid_term_gt"]):
        raise InputError("grid_term_gt must be an object keyed by grid names")
    m.term_gt = {k: None if v is None else _int(v, "grid_term_gt." + k, 0, 100) for k, v in d["grid_term_gt"].items()}
    _attributes(d["attributes"], m)
    m.waivers = _list(d["waivers"], "waivers", 20, _text)
    m.keeps = _list(d["waiver_keeps"], "waiver_keeps", 20, _text)

    def credit(c: Any, w: str) -> Credit:
        o = _obj(c, ("id", "amount", "requires", "whole_loan_until", "mbs_issue_until"), w)
        return Credit(_text(o["id"], w), _dec(o["amount"], w), _list(o["requires"], w, 10, _text), _date(o["whole_loan_until"], w), _date(o["mbs_issue_until"], w))
    m.credits = _list(d["credits"], "credits", 20, credit)
    if len(set(c.id for c in m.credits)) != len(m.credits):
        raise InputError("credits repeats an id")
    return m


def _stated(s: Any, w: str) -> Dict[str, Any]:
    o = _obj(s, ("lines", "credits", "total_pct", "dollars"), w)

    def line(x: Any, v: str) -> Dict[str, Any]:
        lo = _obj(x, ("code", "pct"), v)
        return {"code": _text(lo["code"], v), "pct": _dec(lo["pct"], v)}
    lines = _list(o["lines"], w + ".lines", 30, line)
    if len(set(x["code"] for x in lines)) != len(lines):
        raise InputError("%s.lines repeats a code" % w)
    return {"lines": lines, "credits": _list(o["credits"], w + ".credits", 20, _text), "total_pct": _dec(o["total_pct"], w), "dollars": _dec(o["dollars"], w)}


def load_loans(data: Any) -> List[Loan]:
    keys = ("id", "purpose", "term_years", "amortization", "delivered_ltv", "delivered_cltv", "net_ltv", "borrower_scores", "occupancy",
            "units", "condo", "manufactured", "high_balance", "sub_financing", "program_flags", "delivery", "stated")
    out: List[Loan] = []
    for i, raw in enumerate(_list(data, "loans", 500, lambda x, w: x, 1)):
        w = "loans[%d]" % i
        v = dict(_obj(raw, keys, w))
        v["id"] = _text(v["id"], w + ".id")
        v["purpose"] = _choice(v["purpose"], PURPOSES, w + ".purpose")
        v["term_years"] = _int(v["term_years"], w + ".term_years", 1, 50)
        v["amortization"] = _choice(v["amortization"], ("fixed", "arm"), w + ".amortization")
        v["delivered_ltv"] = _int(v["delivered_ltv"], w + ".delivered_ltv", 0, 200)
        v["delivered_cltv"] = _int(v["delivered_cltv"], w + ".delivered_cltv", 0, 200)
        if v["net_ltv"] is not None:
            _int(v["net_ltv"], w + ".net_ltv", 0, 200)
        v["borrower_scores"] = _list(v["borrower_scores"], w + ".borrower_scores", 4, lambda b, x: _list(b, x, 3, lambda s, y: _int(s, y, 300, 850)))
        v["occupancy"] = _choice(v["occupancy"], OCCUPANCIES, w + ".occupancy")
        v["units"] = _int(v["units"], w + ".units", 1, 4)
        v["condo"] = _choice(v["condo"], CONDOS, w + ".condo")
        v["manufactured"] = _choice(v["manufactured"], MANUFACTURED, w + ".manufactured")
        v["high_balance"] = _bool(v["high_balance"], w + ".high_balance")
        v["sub_financing"] = _choice(v["sub_financing"], SUBS, w + ".sub_financing")
        v["program_flags"] = _list(v["program_flags"], w + ".program_flags", 20, _text)
        dl = _obj(v["delivery"], ("type", "date", "acq_balance"), w + ".delivery")
        v["delivery"] = {"type": _choice(dl["type"], ("whole", "mbs"), w + ".delivery.type"), "date": _date(dl["date"], w + ".delivery.date"),
                         "acq_balance": _dec(dl["acq_balance"], w + ".delivery.acq_balance")}
        if v["stated"] is not None:
            v["stated"] = _stated(v["stated"], w + ".stated")
        out.append(Loan(v))
    if len(set(x.id for x in out)) != len(out):
        raise InputError("loans repeats an id")
    return out


def _no_float(text: str) -> Any:
    raise InputError("a float literal is not allowed; use a decimal string")


def read_json(path: str) -> Any:
    try:
        with open(path, "rb") as fh:
            raw = fh.read(1000001)
    except OSError:
        raise InputError("cannot read file")
    if len(raw) > 1000000:
        raise InputError("larger than 1000000 bytes")
    try:
        return json.loads(raw.decode("utf-8"), parse_float=_no_float, parse_constant=_no_float)
    except UnicodeDecodeError:
        raise InputError("not valid UTF-8")
    except (ValueError, RecursionError):
        raise InputError("invalid JSON")
