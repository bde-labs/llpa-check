# llpa-check

Recheck made-up loan-level price adjustment grids and stacked fees from local JSON.

[![Checks](https://github.com/bde-labs/llpa-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/llpa-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing. Pass a file on your machine.
uvx --from git+https://github.com/bde-labs/llpa-check llpa-check --matrix path/to/matrix.json --loans path/to/loans.json

# Or install as a CLI command, then pass a local file
pipx install git+https://github.com/bde-labs/llpa-check
llpa-check --matrix path/to/matrix.json --loans path/to/loans.json

# Or clone the repository and run the module
git clone https://github.com/bde-labs/llpa-check.git && cd llpa-check
python3 -B -m llpa_check --matrix samples/matrix_clean.json --loans samples/loans_clean.json
```

A clean run of `samples/loans_clean.json` ends with:

```
matrix matrix-lint info: no gaps or overlaps in any grid
L001 score-and-bucket info: purchase grid, score 745, ltv 75, row s740, column c75: 0.7500
L001 attribute-stack info: attributes from the purchase_lcor table: none
L001 waivers-credits-dollars info: dollars 2850.00 on 380000.00 at 0.7500 with 0 credit(s)
L002 score-and-bucket info: lcor grid, score 700, ltv 70, row s700, column c75: 1.7500
L002 attribute-stack info: attributes from the purchase_lcor table: investment 1.7500, arm 0.5000, multi_unit 0.3750
L002 waivers-credits-dollars info: dollars 16625.00 on 380000.00 at 4.3750 with 0 credit(s)
L003 score-and-bucket info: cashout grid, score 702, ltv 80, row s700, column c80: 2.8750
L003 attribute-stack info: attributes from the cashout table: condo 0.7500, sub_financing 0.6250
L003 waivers-credits-dollars info: dollars 16150.00 on 380000.00 at 4.2500 with 0 credit(s)
L004 score-and-bucket info: purchase grid, score 790, ltv 90, row s780, column c97: 0.5000
L004 score-and-bucket info: min_mi grid, score 790, ltv 90, row s780, column c97: 0.7500
L004 attribute-stack info: attributes from the purchase_lcor table: none
L004 waivers-credits-dollars info: waiver homeready set: only min_mi lines are charged
L004 waivers-credits-dollars info: dollars -625.00 on 250000.00 at 0.7500 with 1 credit(s)
loans: 4, errors: 0, warnings: 0
```

A teaching and regression aid for mortgage loan-level price adjustments (LLPAs), run on made-up data. It is not a pricing engine, a rate quote or advice, and it holds no Fannie Mae values: the fixtures copy only the shape of the published table and the two header boundary patterns (a bucket ending just below LTV 30.00 followed by one starting at 30.01, and a score bucket starting above 740 next to one ending at 739).

    python3 -B -m llpa_check --matrix MATRIX.json --loans LOANS.json
    bash check

One line per finding, `<loan id> <check-id> <severity>: <message>` (`matrix` for the matrix), then `loans: N, errors: X, warnings: W`. Exit 1 on any `error`, 0 otherwise, 2 on malformed input. Percents and money are decimal strings.

## Checks

1. `matrix-lint`: every integer LTV from 0 to a grid's `ltv_max` and every score from 300 to 850 must fall in exactly one of that grid's columns and rows. Each gap or overlap range is an `error`.
2. `score-and-bucket` (Selling Guide B3-5.1-02): a borrower's score is the lower of two, the middle of three or a single score; the loan takes the lowest borrower score (borrowers with none are skipped; with none at all the lowest row is used). The grid follows the purpose (`student_cashout` uses `lcor`) and applies only when `term_years` is above its `grid_term_gt`. Loans with the `min_mi` flag also get a `min_mi` line. `error` for no cell or a different stated line.
3. `attribute-stack`: investment, second_home, condo (attached only), manufactured (mh only), arm, sub_financing (only when CLTV is above LTV, never community seconds), high_balance and multi_unit, from the purpose's table. `error` for a missing line, an extra line, a wrong percent or an unknown code.
4. `waivers-credits-dollars`: with a waiver flag, every line except `waiver_keeps` must be zero. A credit applies when all its flags are set and delivery is on or before the sunset for `whole` or `mbs`. Dollars are balance times total percent over 100 plus credits, rounded half-up to cents.

Not modelled: LTV computation, Freddie Mac fees, base price, MI premiums, eligibility.

## Contributing

Bug reports and sanitized fixtures are welcome. Open an [issue](https://github.com/bde-labs/llpa-check/issues) or start a [discussion](https://github.com/bde-labs/llpa-check/discussions). Run `bash check` from the repository root to verify all tests offline.
