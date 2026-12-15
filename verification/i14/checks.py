"""Small constructed invariants only. Does not run the study or load sealed results."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from policy import History, restore, validate, verify, certificate, trace
from courses import evidence, valid_history
from optimal import solve


def checks():
    h = History()
    for mask in (3, 5, 5, 24):
        h.observe(mask)
    validate(restore(h.records) == (h.last, h.prior()) == (24, (8, 7, 12)))
    for regime, valid in (("normal", True), ("conflict", False), ("expired", False)):
        stamp = evidence(h.records, regime, 4)
        validate(valid_history(stamp, 4, h.last) == valid)
        validate(not valid_history(stamp, 5, h.last))
    weights = {1: 2, 2: 1, 4: 1}
    for adaptive in (False, True):
        s = solve(weights, [1, 2, 4], 2, adaptive)
        validate(s["value"] == 4 and s["cost"] == 6)
        for mask in weights:
            path, left, _ = trace(s["plan"], not adaptive, weights, lambda q: bool(mask & q), 2)
            validate(verify(weights, path) == left == [mask])
    validate(certificate(1, [], weights, weights, True)["admitted"] is None)
    validate(verify(weights, [[1, True], [1, False]]) == [])
    try:
        certificate(2, [[1, True]], weights, weights)
    except ValueError:
        pass
    else:
        raise AssertionError("altered reply")
    print("history, invalidation, optimal ties, evidence and abstention OK")


if __name__ == "__main__":
    checks()
