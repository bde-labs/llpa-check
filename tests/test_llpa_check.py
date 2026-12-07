import contextlib
import copy
import io
import os
import unittest
from decimal import Decimal
from typing import Any, Dict, List, Tuple

from llpa_check.checks import loan_findings, matrix_findings
from llpa_check.cli import main
from llpa_check.model import InputError, Loan, Matrix, load_loans, load_matrix, read_json
from llpa_check.rules import borrower_score, credit_state, loan_attributes, loan_score, money

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE: Dict[str, Any] = {
    "id": "T1", "purpose": "purchase", "term_years": 30, "amortization": "fixed", "delivered_ltv": 75, "delivered_cltv": 75, "net_ltv": None,
    "borrower_scores": [[760]], "occupancy": "principal", "units": 1, "condo": "none", "manufactured": "none", "high_balance": False,
    "sub_financing": "none", "program_flags": [], "delivery": {"type": "whole", "date": "2026-11-15", "acq_balance": "380000.00"}, "stated": None,
}


def path(name: str) -> str:
    return os.path.join(ROOT, "samples", name)


def matrix(name: str = "matrix_clean.json") -> Matrix:
    return load_matrix(read_json(path(name)))


def mk(**kw: Any) -> Loan:
    d = copy.deepcopy(BASE)
    d.update(kw)
    return load_loans([d])[0]


def stated(lines: List[Tuple[str, str]], total: str, dollars: str, credits: List[str] = []) -> Dict[str, Any]:
    return {"lines": [{"code": c, "pct": p} for c, p in lines], "credits": list(credits), "total_pct": total, "dollars": dollars}


def run(loan: Loan) -> List[str]:
    return [f.line() for f in loan_findings(matrix(), loan)]


def has(lines: List[str], text: str) -> bool:
    return any(text in x for x in lines)


def cli(args: List[str]) -> Tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(args)
    return code, out.getvalue(), err.getvalue()


class LlpaCheckTests(unittest.TestCase):
    def test_lint_flags_ltv30_and_score740_gaps(self) -> None:
        found = [f.line() for f in matrix_findings(matrix("matrix_gap.json"))]
        self.assertEqual(len(found), 8)
        for grid in ("purchase", "lcor", "cashout", "min_mi"):
            self.assertIn("matrix matrix-lint error: gap in the %s grid: ltv 30 matches no column" % grid, found)
            self.assertIn("matrix matrix-lint error: gap in the %s grid: score 740 matches no row" % grid, found)

    def test_lint_clean_fixture(self) -> None:
        found = [f.line() for f in matrix_findings(matrix())]
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("matrix matrix-lint info: "))
        data = read_json(path("matrix_clean.json"))
        data["ltv_buckets"][1]["lo"] = "29.99"
        self.assertIn("matrix matrix-lint error: overlap in the purchase grid: ltv 30 matches 2 columns (le30, c60)", [f.line() for f in matrix_findings(load_matrix(data))])
        data = read_json(path("matrix_clean.json"))
        data["grids"]["cashout"]["ltv_max"] = 97
        self.assertIn("matrix matrix-lint error: gap in the cashout grid: ltv 81-97 matches no column", [f.line() for f in matrix_findings(load_matrix(data))])

    def test_representative_score_examples(self) -> None:
        self.assertEqual(borrower_score([700, 680, 680]), 680)
        self.assertEqual(borrower_score([700, 700, 680]), 700)
        self.assertIsNone(borrower_score([]))
        self.assertEqual(loan_score(mk(borrower_scores=[[740, 725, 710], [760, 702]])), 702)

    def test_no_score_uses_lowest_row(self) -> None:
        for scores in ([], [[], []]):
            lines = run(mk(borrower_scores=scores, delivered_ltv=60, delivered_cltv=60))
            self.assertTrue(has(lines, "purchase grid, no score, lowest row, ltv 60, row s300, column c60: 2.1250"))

    def test_lcor_uses_its_own_grid(self) -> None:
        lines = run(mk(purpose="lcor", borrower_scores=[[700]], delivered_ltv=70, delivered_cltv=70))
        self.assertTrue(has(lines, "lcor grid, score 700, ltv 70, row s700, column c75: 1.7500"))
        lines = run(mk(borrower_scores=[[700]], delivered_ltv=70, delivered_cltv=70))
        self.assertTrue(has(lines, "purchase grid, score 700, ltv 70, row s700, column c75: 1.2500"))

    def test_15_year_skips_credit_grid_but_cashout_does_not(self) -> None:
        lines = run(mk(term_years=15))
        self.assertTrue(has(lines, "grid purchase not applied: term 15 is not greater than 15"))
        self.assertFalse(has(lines, "purchase grid,"))
        self.assertTrue(has(run(mk(term_years=16)), "purchase grid, score 760"))
        lines = run(mk(purpose="cashout", term_years=15, delivered_ltv=70, delivered_cltv=70))
        self.assertTrue(has(lines, "cashout grid, score 760, ltv 70, row s740, column c75: 1.6250"))
        bad = run(mk(term_years=15, stated=stated([("grid", "0.7500")], "0.7500", "2850.00")))
        self.assertTrue(has(bad, "score-and-bucket error: extra line grid: expected none, stated 0.7500"))

    def test_student_cashout_priced_as_lcor(self) -> None:
        a = run(mk(purpose="student_cashout", borrower_scores=[[700]], delivered_ltv=70, delivered_cltv=70))
        self.assertTrue(has(a, "lcor grid, score 700, ltv 70, row s700, column c75: 1.7500"))
        self.assertTrue(has(a, "attributes from the purchase_lcor table: none"))
        self.assertTrue(has(run(mk(purpose="student_cashout", term_years=15)), "grid lcor not applied: term 15"))

    def test_condo_excluded_for_coop(self) -> None:
        self.assertIn("condo", loan_attributes(mk(condo="attached")))
        for kind in ("coop", "detached", "none"):
            self.assertNotIn("condo", loan_attributes(mk(condo=kind)))
        lines = run(mk(condo="coop", stated=stated([("grid", "0.7500"), ("condo", "0.7500")], "1.5000", "5700.00")))
        self.assertTrue(has(lines, "attribute-stack error: extra line condo: expected none, stated 0.7500"))

    def test_sub_financing_only_when_cltv_gt_ltv_and_not_community_seconds(self) -> None:
        self.assertIn("sub_financing", loan_attributes(mk(sub_financing="closed_end", delivered_cltv=80)))
        self.assertIn("sub_financing", loan_attributes(mk(sub_financing="heloc_drawn", delivered_cltv=76)))
        self.assertNotIn("sub_financing", loan_attributes(mk(sub_financing="closed_end", delivered_cltv=75)))
        self.assertNotIn("sub_financing", loan_attributes(mk(sub_financing="community_seconds", delivered_cltv=95)))
        lines = run(mk(sub_financing="community_seconds", delivered_cltv=95, stated=stated([("grid", "0.7500"), ("sub_financing", "0.5000")], "1.2500", "4750.00")))
        self.assertTrue(has(lines, "attribute-stack error: extra line sub_financing: expected none, stated 0.5000"))

    def test_waiver_keeps_min_mi_only(self) -> None:
        kw: Dict[str, Any] = {"program_flags": ["homeready", "min_mi"], "delivered_ltv": 90, "delivered_cltv": 90, "occupancy": "second_home"}
        ok = run(mk(stated=stated([("grid", "0.0000"), ("min_mi", "0.8750"), ("second_home", "0.0000")], "0.8750", "3325.00"), **kw))
        self.assertFalse(has(ok, " error: "))
        self.assertTrue(has(ok, "waiver homeready set: only min_mi lines are charged"))
        bad = run(mk(stated=stated([("grid", "0.7500"), ("min_mi", "0.8750"), ("second_home", "1.1250")], "2.7500", "10450.00"), **kw))
        self.assertTrue(has(bad, "error: waiver homeready set but line grid is stated 0.7500, expected 0"))
        self.assertTrue(has(bad, "error: waiver homeready set but line second_home is stated 1.1250, expected 0"))
        self.assertTrue(has(bad, "error: total_pct mismatch: expected 0.8750, stated 2.7500"))

    def test_credit_sunset_whole_vs_mbs(self) -> None:
        credit = matrix().credits[0]
        flags = ["homeready", "ami_le_50", "fthb"]

        def state(kind: str, day: str, f: List[str] = flags) -> str:
            return credit_state(credit, mk(program_flags=f, delivery={"type": kind, "date": day, "acq_balance": "100000.00"}))

        self.assertEqual(state("whole", "2027-02-28"), "applies")
        self.assertEqual(state("whole", "2027-03-01"), "sunset")
        self.assertEqual(state("mbs", "2027-02-01"), "applies")
        self.assertEqual(state("mbs", "2027-02-02"), "sunset")
        self.assertEqual(state("whole", "2027-01-01", ["homeready", "fthb"]), "flags")
        lines = run(mk(program_flags=flags, delivery={"type": "mbs", "date": "2027-02-02", "acq_balance": "100000.00"},
                       stated=stated([("grid", "0.0000")], "0.0000", "-2500.00", ["homeready_vli_fthb"])))
        self.assertTrue(has(lines, "credit homeready_vli_fthb not applied: mbs delivery on 2027-02-02 is after its sunset 2027-02-01"))
        self.assertTrue(has(lines, "error: extra credit homeready_vli_fthb: it does not apply to this loan"))

    def test_dollars_from_acquisition_balance(self) -> None:
        kw: Dict[str, Any] = {"borrower_scores": [[600]], "delivered_ltv": 50, "delivered_cltv": 50}
        lines = run(mk(stated=stated([("grid", "2.1250")], "2.1250", "8075.00"), **kw))
        self.assertFalse(has(lines, " error: "))
        self.assertTrue(has(lines, "dollars 8075.00 on 380000.00 at 2.1250 with 0 credit(s)"))
        wrong = run(mk(stated=stated([("grid", "2.1250")], "2.1250", "8074.99"), **kw))
        self.assertTrue(has(wrong, "dollars mismatch: expected 8075.00, stated 8074.99"))
        self.assertEqual(money(Decimal("0.005")), Decimal("0.01"))
        self.assertEqual(money(Decimal("-0.005")), Decimal("-0.01"))

    def test_float_input_exit_2(self) -> None:
        code, out, err = cli(["--matrix", path("matrix_clean.json"), "--loans", path("loans_float.json")])
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "error: " + path("loans_float.json") + ": a float literal is not allowed; use a decimal string" + chr(10))
        self.assertEqual(cli([])[2], "error: expected --matrix FILE --loans FILE" + chr(10))
        with self.assertRaises(InputError):
            load_loans([dict(BASE, delivered_ltv=True)])

    def test_ambiguous_by_ltv_attribute_rejected(self) -> None:
        for prepend in (False, True):
            data = read_json(path("matrix_clean.json"))
            wide = {"id": "arm_wide", "lo": 0, "hi": 97, "lo_incl": True, "hi_incl": True}
            if prepend:
                data["ltv_buckets"].insert(0, wide)
            else:
                data["ltv_buckets"].append(wide)
            data["attributes"]["purchase_lcor"]["arm"]["by_ltv"]["arm_wide"] = "2.0000"
            m = load_matrix(data)
            lint = [f.line() for f in matrix_findings(m)]
            self.assertTrue(any("matrix matrix-lint error: overlap in purchase_lcor.arm: ltv 61-75 matches 2 buckets" in x for x in lint))
            loan = mk(amortization="arm", delivered_ltv=75, delivered_cltv=75,
                      stated=stated([("grid", "0.7500"), ("arm", "0.5000")], "1.2500", "4750.00"))
            lines = [f.line() for f in loan_findings(m, loan)]
            self.assertTrue(any("T1 attribute-stack error: ambiguous rate: ltv 75 matches 2 buckets for arm in the purchase_lcor table" in x for x in lines))
            self.assertFalse(has(lines, "arm 0.5000"))
            self.assertFalse(has(lines, "arm 2.0000"))

    def test_duplicate_matrix_credit_id_rejected(self) -> None:
        data = read_json(path("matrix_clean.json"))
        data["credits"].append(copy.deepcopy(data["credits"][0]))
        with self.assertRaises(InputError) as ctx:
            load_matrix(data)
        self.assertIn("credits repeats an id", str(ctx.exception))

    def test_cli_clean_sample_exit_0(self) -> None:
        code, out, err = cli(["--matrix", path("matrix_clean.json"), "--loans", path("loans_clean.json")])
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith("loans: 4, errors: 0, warnings: 0" + chr(10)))

    def test_cli_bad_sample_exit_1(self) -> None:
        code, out, err = cli(["--matrix", path("matrix_clean.json"), "--loans", path("loans_bad.json")])
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(out.endswith("loans: 3, errors: 8, warnings: 0" + chr(10)))
        self.assertEqual(cli(["--matrix", path("matrix_gap.json"), "--loans", path("loans_clean.json")])[0], 1)


if __name__ == "__main__":
    unittest.main()
