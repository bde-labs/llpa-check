"""Pure lookups: borrower score, grid cell, attribute charges, credits and dollars."""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import List, Optional, Tuple

from .model import ATTRIBUTES, Credit, Loan, Matrix

PCT_Q = Decimal("0.0001")
CENT = Decimal("0.01")


def fmt_pct(d: Decimal) -> str:
    d = d + Decimal(0)
    q = d.quantize(PCT_Q)
    return format(q, "f") if q == d else format(d.normalize(), "f")


def money(d: Decimal) -> Decimal:
    return (d + Decimal(0)).quantize(CENT, rounding=ROUND_HALF_UP)


def fmt_money(d: Decimal) -> str:
    return format(money(d), "f")


def borrower_score(scores: List[int]) -> Optional[int]:
    """Lower of two, middle of three, a single score as is, nothing for no score."""
    if not scores:
        return None
    ordered = sorted(scores)
    if len(ordered) == 3:
        return ordered[1]
    return ordered[0]


def loan_score(loan: Loan) -> Optional[int]:
    found = [s for s in (borrower_score(b) for b in loan.scores) if s is not None]
    return min(found) if found else None


def matching(buckets: dict, ids: List[str], value: int) -> List[str]:
    return [i for i in ids if buckets[i].contains(value)]


def grid_name_for(loan: Loan) -> str:
    if loan.purpose == "student_cashout":
        return "lcor"
    return loan.purpose


def grid_applies(matrix: Matrix, name: str, loan: Loan) -> bool:
    limit = matrix.term_gt.get(name)
    return limit is None or loan.term_years > limit


def lowest_row(matrix: Matrix, name: str) -> str:
    rows = matrix.grids[name].rows
    best = None
    for rid in rows:
        if best is None or matrix.scores[rid].lo < matrix.scores[best].lo:
            best = rid
    assert best is not None
    return best


def lookup(matrix: Matrix, name: str, score: Optional[int], ltv: int) -> Tuple[Optional[Decimal], str, str]:
    """Return (cell, description, problem). A problem means there is no cell."""
    grid = matrix.grids[name]
    if ltv > grid.ltv_max:
        return None, "", "ltv %d is above the %s grid maximum of %d" % (ltv, name, grid.ltv_max)
    cols = matching(matrix.ltv, grid.columns, ltv)
    if not cols:
        return None, "", "ltv %d matches no column of the %s grid" % (ltv, name)
    if len(cols) > 1:
        return None, "", "ltv %d matches %d columns of the %s grid (%s)" % (ltv, len(cols), name, ", ".join(cols))
    if score is None:
        row = lowest_row(matrix, name)
    else:
        rows = matching(matrix.scores, list(grid.rows), score)
        if not rows:
            return None, "", "score %d matches no row of the %s grid" % (score, name)
        if len(rows) > 1:
            return None, "", "score %d matches %d rows of the %s grid (%s)" % (score, len(rows), name, ", ".join(rows))
        row = rows[0]
    cell = grid.rows[row][grid.columns.index(cols[0])]
    desc = "row %s, column %s" % (row, cols[0])
    if cell is None:
        return None, desc, "the %s grid cell at %s is empty" % (name, desc)
    return cell, desc, ""


def loan_attributes(loan: Loan) -> List[str]:
    out = []
    for code in ATTRIBUTES:
        if code == "investment":
            on = loan.occupancy == "investment"
        elif code == "second_home":
            on = loan.occupancy == "second_home"
        elif code == "condo":
            on = loan.condo == "attached"
        elif code == "manufactured":
            on = loan.manufactured == "mh"
        elif code == "arm":
            on = loan.arm
        elif code == "sub_financing":
            on = loan.sub in ("closed_end", "heloc_drawn") and loan.cltv > loan.ltv
        elif code == "high_balance":
            on = loan.high_balance
        else:
            on = loan.units >= 2
        if on:
            out.append(code)
    return out


def attribute_group(loan: Loan) -> str:
    return "cashout" if loan.purpose == "cashout" else "purchase_lcor"


def attribute_lookup(matrix: Matrix, group: str, code: str, ltv: int) -> Tuple[Optional[Decimal], str]:
    """Return (pct, problem). A problem means multiple by_ltv buckets matched."""
    rule = matrix.attributes.get(group, {}).get(code)
    if rule is None:
        return None, ""
    if "flat" in rule:
        return rule["flat"], ""
    ids = [bid for bid in matrix.ltv if bid in rule["by_ltv"]]
    hits = matching(matrix.ltv, ids, ltv)
    if len(hits) > 1:
        return None, "ltv %d matches %d buckets for %s in the %s table (%s)" % (ltv, len(hits), code, group, ", ".join(hits))
    if len(hits) == 1:
        return rule["by_ltv"][hits[0]], ""
    return None, ""


def attribute_pct(matrix: Matrix, group: str, code: str, ltv: int) -> Optional[Decimal]:
    pct, problem = attribute_lookup(matrix, group, code, ltv)
    if problem:
        raise ValueError(problem)
    return pct


def sunset(credit: Credit, kind: str) -> date:
    return credit.whole_until if kind == "whole" else credit.mbs_until


def credit_state(credit: Credit, loan: Loan) -> str:
    """Return applies, flags or sunset."""
    if not all(r in loan.flags for r in credit.requires):
        return "flags"
    return "applies" if loan.delivery_date <= sunset(credit, loan.delivery_type) else "sunset"
