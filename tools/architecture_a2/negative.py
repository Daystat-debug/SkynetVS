"""Mutation tests for the evidence verifier. Work only on in-memory copies."""
from copy import deepcopy


def mutations(rows, controls):
    from check import check_rows, check_controls
    tests = []

    def reject(label, data, check):
        try:
            check(data)
        except (ValueError, KeyError, IndexError, TypeError):
            tests.append(label)
            return
        raise AssertionError(label)

    reject("missing_scenario", rows[1:], check_rows)
    for name, field, value in (("timer_id", "timer_id", "other"), ("deadline", "deadline", 9000),
                               ("operation", "operation", "other"), ("state", "state", "cancelled"),
                               ("generation", "generation", 0)):
        data = deepcopy(rows)
        data[0]["rows"][0]["reply"]["observed"][field] = value
        reject(name, data, check_rows)
    data = deepcopy(rows)
    data[0]["rows"][0]["snapshot"]["effects"].clear()
    reject("no_external_effect", data, check_rows)
    data = deepcopy(rows)
    events = data[0]["rows"][0]["events"]
    events.insert(0, events.pop(-2))
    reject("speech_before_receipt", data, check_rows)
    data = deepcopy(rows)
    row = next(c for c in data if c["name"] == "crash-set-applied")
    row["after"][-1]["snapshot"]["calls"].append(row["cut"]["calls"][0])
    reject("duplicate_recovery", data, check_rows)
    data = deepcopy(rows)
    next(c for c in data if c["name"] == "crash-cancel-entered")["exit"] = 0
    reject("no_process_death", data, check_rows)
    data = deepcopy(controls)
    data["legacy"].pop()
    reject("missing_legacy_edge", data, check_controls)
    data = deepcopy(controls)
    data["observed"]["calls"].append(data["observed"]["calls"][0])
    reject("concurrent_duplicate", data, check_controls)
    return tests
