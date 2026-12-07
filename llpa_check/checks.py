"""The four checks. Each returns findings; none touches the file system."""
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from .model import ATTRIBUTES, Loan, Matrix
from .rules import (attribute_group, attribute_lookup, credit_state, fmt_money, fmt_pct, grid_applies, grid_name_for, loan_attributes,
                    loan_score, lookup, matching, money, sunset)

LINT = "matrix-lint"
SCORE = "score-and-bucket"
STACK = "attribute-stack"
MONEY = "waivers-credits-dollars"


class Finding:
    def __init__(self, subject: str, check: str, severity: str, message: str) -> None:
        self.subject = subject
        self.check = check
        self.severity = severity
        self.message = message

    def line(self) -> str:
        return "%s %s %s: %s" % (self.subject, self.check, self.severity, self.message)


def _runs(values: List[Tuple[int, Tuple[str, ...]]]) -> List[Tuple[int, int, Tuple[str, ...]]]:
    out: List[Tuple[int, int, Tuple[str, ...]]] = []
    for v, ids in values:
        if out and out[-1][1] == v - 1 and out[-1][2] == ids:
            out[-1] = (out[-1][0], v, ids)
        else:
            out.append((v, v, ids))
    return out


def _span(lo: int, hi: int) -> str:
    return str(lo) if lo == hi else "%d-%d" % (lo, hi)


def matrix_findings(matrix: Matrix) -> List[Finding]:
    out: List[Finding] = []
    for name in ("purchase", "lcor", "cashout", "min_mi"):
        if name not in matrix.grids:
            continue
        grid = matrix.grids[name]
        axes = (("ltv", range(0, grid.ltv_max + 1), matrix.ltv, grid.columns, "column"),
                ("score", range(300, 851), matrix.scores, list(grid.rows), "row"))
        for label, values, buckets, ids, noun in axes:
            hit = [(v, tuple(matching(buckets, ids, v))) for v in values]
            for lo, hi, found in _runs(hit):
                if len(found) == 1:
                    continue
                if not found:
                    out.append(Finding("matrix", LINT, "error", "gap in the %s grid: %s %s matches no %s" % (name, label, _span(lo, hi), noun)))
                else:
                    out.append(Finding("matrix", LINT, "error", "overlap in the %s grid: %s %s matches %d %ss (%s)" % (
                        name, label, _span(lo, hi), len(found), noun, ", ".join(found))))
    for group in ("purchase_lcor", "cashout"):
        for code, rule in matrix.attributes.get(group, {}).items():
            if "by_ltv" not in rule:
                continue
            ids = [bid for bid in matrix.ltv if bid in rule["by_ltv"]]
            hit = [(v, tuple(matching(matrix.ltv, ids, v))) for v in range(0, 201)]
            for lo, hi, found in _runs(hit):
                if len(found) > 1:
                    out.append(Finding("matrix", LINT, "error", "overlap in %s.%s: ltv %s matches %d buckets (%s)" % (
                        group, code, _span(lo, hi), len(found), ", ".join(found))))
    if not out:
        out.append(Finding("matrix", LINT, "info", "no gaps or overlaps in any grid"))
    return out


class Stated:
    def __init__(self, loan: Loan) -> None:
        self.on = loan.stated is not None
        self.lines: Dict[str, Decimal] = {}
        if loan.stated is not None:
            self.lines = {x["code"]: x["pct"] for x in loan.stated["lines"]}


def _compare(f: List[Finding], loan: Loan, st: Stated, check: str, code: str, expected: Optional[Decimal], skip: bool) -> None:
    if not st.on or skip:
        return
    got = st.lines.get(code)
    if expected is None and got is None:
        return
    if expected is not None and got is None:
        if expected != 0:
            f.append(Finding(loan.id, check, "error", "missing line %s: expected %s, stated none" % (code, fmt_pct(expected))))
    elif expected is None and got is not None:
        if got != 0:
            f.append(Finding(loan.id, check, "error", "extra line %s: expected none, stated %s" % (code, fmt_pct(got))))
    elif expected != got:
        f.append(Finding(loan.id, check, "error", "wrong percent on %s: expected %s, stated %s" % (code, fmt_pct(expected), fmt_pct(got))))


def loan_findings(matrix: Matrix, loan: Loan) -> List[Finding]:
    f: List[Finding] = []
    st = Stated(loan)
    waived = [x for i, x in enumerate(loan.flags) if x in matrix.waivers and x not in loan.flags[:i]]
    score = loan_score(loan)
    lines: Dict[str, Decimal] = {}

    def skipped(code: str) -> bool:
        return bool(waived) and code not in matrix.keeps

    gname = grid_name_for(loan)
    shown = "no score, lowest row" if score is None else "score %d" % score
    for code, name in (("grid", gname), ("min_mi", "min_mi")):
        if code == "min_mi" and "min_mi" not in loan.flags:
            _compare(f, loan, st, SCORE, "min_mi", None, skipped("min_mi"))
            continue
        if name not in matrix.grids:
            f.append(Finding(loan.id, SCORE, "warn", "grid %s is not in the matrix; no %s line expected" % (name, code)))
            _compare(f, loan, st, SCORE, code, None, skipped(code))
            continue
        if not grid_applies(matrix, name, loan):
            f.append(Finding(loan.id, SCORE, "info", "grid %s not applied: term %d is not greater than %d" % (name, loan.term_years, matrix.term_gt[name] or 0)))
            _compare(f, loan, st, SCORE, code, None, skipped(code))
            continue
        use = loan.net_ltv if code == "min_mi" and loan.net_ltv is not None else loan.ltv
        cell, desc, problem = lookup(matrix, name, score, use)
        if problem:
            f.append(Finding(loan.id, SCORE, "error", "no cell: " + problem))
            continue
        assert cell is not None
        lines[code] = cell
        f.append(Finding(loan.id, SCORE, "info", "%s grid, %s, ltv %d, %s: %s" % (name, shown, use, desc, fmt_pct(cell))))
        _compare(f, loan, st, SCORE, code, cell, skipped(code))

    group = attribute_group(loan)
    on = loan_attributes(loan)
    applied: List[str] = []
    for code in ATTRIBUTES:
        if code not in on:
            _compare(f, loan, st, STACK, code, None, skipped(code))
            continue
        if code not in matrix.attributes.get(group, {}):
            f.append(Finding(loan.id, STACK, "warn", "%s applies but the %s table has no rate for it; no line expected" % (code, group)))
            _compare(f, loan, st, STACK, code, None, skipped(code))
            continue
        pct, problem = attribute_lookup(matrix, group, code, loan.ltv)
        if problem:
            f.append(Finding(loan.id, STACK, "error", "ambiguous rate: " + problem))
            continue
        if pct is not None:
            lines[code] = pct
            applied.append("%s %s" % (code, fmt_pct(pct)))
        _compare(f, loan, st, STACK, code, pct, skipped(code))
    f.append(Finding(loan.id, STACK, "info", "attributes from the %s table: %s" % (group, ", ".join(applied) if applied else "none")))
    if st.on:
        for code in st.lines:
            if code not in ("grid", "min_mi") and code not in ATTRIBUTES:
                f.append(Finding(loan.id, STACK, "error", "unknown stated line code %s" % code))

    total = sum((p for c, p in lines.items() if not skipped(c)), Decimal(0))
    credits = [c for c in matrix.credits if credit_state(c, loan) == "applies"]
    if loan.delivery_date < matrix.as_of:
        f.append(Finding(loan.id, MONEY, "warn", "delivery %s is before the matrix date %s" % (loan.delivery_date, matrix.as_of)))
    owed = money(loan.balance * total / Decimal(100) + sum((c.amount for c in credits), Decimal(0)))
    if waived:
        f.append(Finding(loan.id, MONEY, "info", "waiver %s set: only %s lines are charged" % (", ".join(waived), ", ".join(matrix.keeps) or "no")))
        if st.on:
            for code, got in st.lines.items():
                if code not in matrix.keeps and got != 0:
                    f.append(Finding(loan.id, MONEY, "error", "waiver %s set but line %s is stated %s, expected 0" % (waived[0], code, fmt_pct(got))))
    for c in matrix.credits:
        state = credit_state(c, loan)
        if state == "sunset":
            f.append(Finding(loan.id, MONEY, "info", "credit %s not applied: %s delivery on %s is after its sunset %s" % (
                c.id, loan.delivery_type, loan.delivery_date, sunset(c, loan.delivery_type))))
    if st.on:
        assert loan.stated is not None
        given = loan.stated["credits"]
        for c in credits:
            if c.id not in given:
                f.append(Finding(loan.id, MONEY, "error", "missing credit %s: expected %s, stated none" % (c.id, fmt_money(c.amount))))
        known = [c.id for c in matrix.credits]
        for i, cid in enumerate(given):
            if cid in given[:i]:
                f.append(Finding(loan.id, MONEY, "error", "credit %s is stated twice" % cid))
            elif cid not in known:
                f.append(Finding(loan.id, MONEY, "error", "extra credit %s: not in the matrix" % cid))
            elif cid not in [c.id for c in credits]:
                f.append(Finding(loan.id, MONEY, "error", "extra credit %s: it does not apply to this loan" % cid))
        if loan.stated["total_pct"] != total:
            f.append(Finding(loan.id, MONEY, "error", "total_pct mismatch: expected %s, stated %s" % (fmt_pct(total), fmt_pct(loan.stated["total_pct"]))))
        if loan.stated["dollars"] != owed:
            f.append(Finding(loan.id, MONEY, "error", "dollars mismatch: expected %s, stated %s" % (fmt_money(owed), fmt_money(loan.stated["dollars"]))))
        else:
            f.append(Finding(loan.id, MONEY, "info", "dollars %s on %s at %s with %d credit(s)" % (fmt_money(owed), fmt_money(loan.balance), fmt_pct(total), len(credits))))
    else:
        f.append(Finding(loan.id, MONEY, "info", "no stated values; expected total %s and dollars %s" % (fmt_pct(total), fmt_money(owed))))
    return f
