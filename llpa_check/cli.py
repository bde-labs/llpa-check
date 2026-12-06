import sys
from typing import List

from .checks import Finding, loan_findings, matrix_findings
from .model import InputError, load_loans, load_matrix, read_json

USAGE = "error: expected --matrix FILE --loans FILE"


def main(argv: List[str]) -> int:
    if len(argv) != 4 or argv[0] != "--matrix" or argv[2] != "--loans" or argv[1] == "" or argv[3] == "":
        print(USAGE, file=sys.stderr)
        return 2
    path = argv[1]
    found: List[Finding] = []
    try:
        matrix = load_matrix(read_json(path))
        path = argv[3]
        loans = load_loans(read_json(path))
    except InputError as exc:
        print("error: %s: %s" % (path, exc), file=sys.stderr)
        return 2
    found += matrix_findings(matrix)
    for loan in loans:
        found += loan_findings(matrix, loan)
    for f in found:
        print(f.line())
    errors = sum(1 for f in found if f.severity == "error")
    warns = sum(1 for f in found if f.severity == "warn")
    print("loans: %d, errors: %d, warnings: %d" % (len(loans), errors, warns))
    return 1 if errors else 0


def main_cli() -> int:
    return main(sys.argv[1:])
