"""Пересчёт d6 по назначениям (цель, место ошибки) и фактическим ответам."""
import argparse
import gzip
import json
from collections import Counter
from copy import deepcopy
from itertools import combinations_with_replacement
from math import comb
from pathlib import Path


GOALS = tuple(g for g in range(64) if g.bit_count() == 2)
MASKS = range(64)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def design(b):
    """Каждый бит кодирует целый опыт. Блок из b + 1 битов относится к одной цели."""
    total = (1 << ((b + 1) * len(GOALS))) - 1
    clean = sum(1 << (i * (b + 1)) for i in range(len(GOALS)))
    columns = []
    for t in range(1, b + 1):
        yes = []
        for mask in MASKS:
            rows = 0
            for i, g in enumerate(GOALS):
                for e in range(b + 1):
                    if (mask & g == g) ^ (t == e):
                        rows |= 1 << (i * (b + 1) + e)
            yes.append(rows)
        columns.append(yes)
    return total, clean, columns


def singles(rows, size):
    """Какие опыты в этом листе дают доказанную пару."""
    if not rows:
        return 0
    block = (rows.bit_length() - 1) // size
    return rows if (rows >> (block * size)) << (block * size) == rows else 0


def score(rows, clean, b):
    return rows.bit_count() + (b - 1) * (rows & clean).bit_count()


def trees(b):
    total, clean, columns = design(b)
    tried = Counter()
    saved = {}
    size = b + 1
    blocks = [0] + [((1 << size) - 1) << ((n // size) * size)
                    for n in range(total.bit_length())]

    def best(rows, depth):
        # Для B=3 не сливаем даже одинаковые назначения.
        # При B=4 запоминаем только буквально совпавшие множества опытов.
        key = depth, rows
        if key in saved:
            return saved[key]
        tried[depth] += 64
        values = []
        if depth == b - 1:
            for yes in columns[depth]:
                # Проверяем однозначность по крайним битам обоих листьев.
                right = rows & yes
                left = rows ^ right
                ok = 0
                if right & blocks[right.bit_length()] == right:
                    ok = right
                if left & blocks[left.bit_length()] == left:
                    ok |= left
                if ok:
                    values.append(score(ok, clean, b))
            value = max(values, default=0)
        else:
            for yes in columns[depth]:
                left = best(rows & ~yes, depth + 1)
                right = best(rows & yes, depth + 1)
                values.append(left + right)
            value = max(values)
        if depth == 0:
            return values
        if b == 4:
            saved[key] = value
        return value

    roots = best(total, 0)
    counts = [tried[t] for t in range(b)]
    result = dict(M=max(roots), denominator=30 * b, by_question=roots, masks_by_depth=counts)
    if b == 3:
        require(counts == [64 * 128**t for t in range(3)], "tree coverage")
    result.update(guarantee(b))
    saved.clear()
    return result


def guarantee(b):
    # Если гарантированы две цели, добавляем третью произвольную. У двух из
    # трёх совпадёт честный первый бит. После него им нужно по b строк,
    # а ещё одной цели нужна хотя бы одна. Все три множества попарно
    # не пересекаются, поскольку обязательны как минимум две из этих целей.
    room = 1 << (b - 1)
    needed = 2 * b + 1
    require(needed > room, "inconclusive packing")
    _, _, columns = design(b)
    witnesses = []
    for i, mask in enumerate(GOALS):
        yes = [col[mask] for col in columns[:3]]
        good = (yes[0] & yes[1]) | (yes[1] & yes[2]) | (yes[2] & yes[0])
        require(good == ((1 << (b + 1)) - 1) << (i * (b + 1)), "triple")
        witnesses.append(mask)
    require(witnesses, "missing witness")
    return dict(G=1, triple_witnesses=witnesses, suffixes_needed=needed, suffixes_available=room)


def lists(b):
    total, clean, columns = design(b)
    seen = 0
    best_m = best_g = -1
    for masks in combinations_with_replacement(MASKS, b):
        cells = [total]
        for col, q in zip(columns, masks):
            answers = col[q]
            cells = [x for r in cells for x in (r & answers, r & ~answers) if x]
        good = 0
        for r in cells:
            good |= singles(r, b + 1)
        m = score(good, clean, b)
        guaranteed = clean
        for e in range(b + 1):
            guaranteed &= good >> e
        g = guaranteed.bit_count()
        if m > best_m:
            best_m, arg_m = m, masks
        if g > best_g:
            best_g, arg_g = g, masks
        seen += 1
    require(seen == comb(63 + b, b), "list coverage")
    return dict(M=best_m, denominator=30 * b, G=best_g, lists=seen, first_M=arg_m, first_G=arg_g)


BUDGETS = range(3, 8)
METHODS = {"mean": "tree", "tree_G": "tree", "fixed": "list", "fixed_G": "list",
           "stop": "tree", "triple": "triple"}
for law in ("N", "H0", "H2", "U"):
    METHODS[law + "safe"] = "tree"
    METHODS[law + "R"] = "repeat"
LIBRARY_SIZE = {(3, "tree"): 22, (4, "tree"): 80, (3, "list"): 9, (4, "list"): 11}
OLD = {"original_safe": 3, "original_repeat": 7}


def shape(plan, depth):
    """Проверяем также синтаксис обеих ветвей вне области одной инверсии."""
    if plan == []:
        return
    require(depth and isinstance(plan, list) and len(plan) == 3 and plan[0] in MASKS, "node")
    shape(plan[1], depth - 1)
    shape(plan[2], depth - 1)


def question(row, answers, solved):
    """Следующий вопрос или остановка. Нет доступа к цели и назначению инверсии."""
    mode = row["mode"]
    plan = row["plan"]
    if len(answers) == row["budget"]:
        return None
    if mode == "triple":
        return (plan[len(answers)], 0) if len(answers) < 3 else None
    if solved and mode not in OLD:
        return None
    if mode == "list":
        return plan[len(answers)], 0
    rest = answers
    while plan:
        if not rest:
            return plan[0], 0
        if mode in ("repeat", "original_repeat"):
            if len(rest) == 1 or (len(rest) == 2 and rest[0] != rest[1]):
                return plan[0], 1
            width = 2 if rest[0] == rest[1] else 3
            outcome = int(sum(rest[:width]) >= 2)
        else:
            width, outcome = 1, rest[0]
        rest = rest[width:]
        plan = plan[1 + outcome]
    require(not rest, "after leaf")
    return None


def alternatives(events):
    # Перечитываем весь префикс. Прежние множества пар здесь не используются.
    clean = one = 0
    slot = {}
    for i, goal in enumerate(GOALS):
        flips = [t for t, (q, bit, *_) in enumerate(events, 1)
                 if (q & goal == goal) != bit]
        if len(flips) == 1:
            one |= 1 << i
            slot[goal] = flips[0]
        elif not flips:
            clean |= 1 << i
            slot[goal] = 0
    return clean, one, slot


def expected(row, counts):
    """Все достижимые последовательности, включая обрывы повторного вопроса."""
    b, mode = row["budget"], row["mode"]
    paths = {}

    def walk(bits, events, repeats, slot):
        query = question(row, bits, len(slot) == 1)
        if query is not None:
            q, repeat = query
            for bit in (0, 1):
                event = [q, bit]
                trace = events + [event]
                clean, one, compatible = alternatives(trace)
                if not compatible:
                    counts["impossible_edges"] += 1
                    continue
                counts["possible_edges"] += 1
                event.extend([clean, one])
                walk(bits + [bit], trace, repeats + repeat, compatible)
            return
        proof = next(iter(slot)) if len(slot) == 1 else 0
        if mode == "triple":
            require(proof == (row["anchor"] if sum(bits) >= 2 else 0), "majority")
        for goal, inverted in slot.items():
            assignments = [inverted]
            if not inverted and mode not in OLD:
                assignments.extend(range(len(bits) + 1, b + 1))
            for e in assignments:
                require((goal, e) not in paths, "ambiguous plan")
                paths[goal, e] = [events, proof, repeats]

    walk([], [], 0, dict.fromkeys(GOALS, 0))
    for goal in GOALS:
        horizon = len(paths[goal, 0][0]) if mode in OLD else b
        require({e for h, e in paths if h == goal} == set(range(horizon + 1)), "inversion slots")
    return paths


def audit(row, counts):
    b, mode, plan = row["budget"], row["mode"], row["plan"]
    if mode == "triple":
        require(plan == [row["anchor"]] * 3, "triple plan")
    elif mode == "list":
        require(len(plan) == b and all(q in MASKS for q in plan), "list")
    else:
        shape(plan, 3 if mode in OLD or mode == "repeat" or row["name"].endswith("safe") else b)
    if row["name"] == "stop":
        require(plan == [], "refusal plan")
    available = expected(row, counts)
    wins = Counter()
    utility = [0, 0, 0]
    counts["plans"] += 1
    for goal, e, events, issued, repeats in row["paths"]:
        require((goal, e) in available, "duplicate or unexpected path")
        cost = len(events)
        require(cost <= b, "budget exceeded")
        trace, proof, extra = available.pop((goal, e))
        require(len(trace) == cost, "stopping")
        for actual, computed in zip(events, trace):
            require(actual[:2] == computed[:2], "question or bit")
            require(actual[2:] == computed[2:], "lost or extra alternative")
        require(issued == proof, "missed proof" if not issued else "false issue")
        require(repeats == extra, "repeat price")
        counts["paths"] += 1
        counts["events"] += cost
        counts[f"length_{cost}"] += 1
        counts["repeat_events"] += repeats
        counts["clean" if not e else "flipped" if e <= cost else "unused"] += 1
        weight = b if not e and mode not in OLD else 1
        counts["mass"] += weight
        counts["weighted_cost"] += cost * weight
        counts["weighted_repeats"] += repeats * weight
        counts[f"assigned_{e}"] += 1
        if not issued:
            counts["refused"] += 1
            continue
        require(issued == goal and issued in GOALS, "wrong target")
        counts["correct"] += 1
        counts["weighted_correct"] += weight
        counts[f"correct_{e}"] += 1
        wins[goal] += 1
        utility[(goal & row["anchor"]).bit_count()] += weight
        asked = {event[0] for event in events}
        # Сравниваем подмножества со значениями конъюнкции двух признаков.
        i, j = [n for n in range(6) if issued & (1 << n)]
        for world in MASKS:
            result = (world >> i) & (world >> j) & 1
            require(result == (world & goal == goal), "predicate")
        counts["worlds"] += 64
        counts["unasked_worlds"] += 64 - len(asked)
    require(not available, "missing path")
    if mode not in OLD:
        counts["G"] += sum(n == b + 1 for n in wins.values())
    if "utilities" in row:
        require(row["utilities"] == utility, "utilities")


def controls(rows):
    # Одно изменение на копии, положительный вариант уже проверен полностью.
    rejected = {}

    def sample(name):
        row = deepcopy(next(r for r in rows if r["budget"] == 3 and r["name"] == name
                            and r["anchor"] in (0, 3)))
        row["paths"].sort()
        return row

    def reject(key, row, expected_error):
        try:
            audit(row, Counter())
        except ValueError as exc:
            require(str(exc) == expected_error, "unexpected rejection")
            rejected[key] = expected_error
            return
        raise ValueError(f"mutation accepted: {key}")

    row = sample("triple")
    row["paths"][0][2][0][3] &= ~2
    reject("remove_rival", row, "lost or extra alternative")
    row = sample("triple")
    row["paths"][0][3] = 5
    reject("wrong_target", row, "false issue")
    row = sample("triple")
    row["paths"][0][3] = 0
    reject("skip_decision", row, "missed proof")
    row = sample("triple")
    row["paths"][0][2].append([3, 1, 1, 0])
    reject("overrun", row, "budget exceeded")
    row = sample("mean")
    row["plan"].pop()
    reject("missing_child", row, "node")
    row = sample("mean")
    row["plan"][1] = []
    reject("premature_leaf", row, "stopping")
    row = sample("NR")
    row["paths"][0][4] -= 1
    reject("unpaid_repeat", row, "repeat price")
    row = sample("NR")
    row["paths"][0][2][-1][1] ^= 1
    reject("changed_bit", row, "question or bit")
    row = sample("mean")
    row["paths"].pop()
    reject("missing_assignment", row, "missing path")
    return rejected


def convert(plan, anchor):
    # Порядок битов при возврате из координат с опорой 3.
    bits = sorted((1 << i for i in range(6)), key=lambda bit: not bit & anchor)
    if not plan:
        return []
    q = sum(bit for i, bit in enumerate(bits) if plan[0] >> i & 1)
    return [q, convert(plan[1], anchor), convert(plan[2], anchor)]


def inventory(data):
    require(set(data) == {"runs", "library", "legacy"}, "families")
    base = {"name", "anchor", "mode", "plan", "paths", "budget"}
    for family, rows in data.items():
        fields = base | ({"utilities"} if family == "library" else set())
        for row in rows:
            require(set(row) == fields, "fields")
    runs = {}
    for row in data["runs"]:
        name = row["name"]
        require(row["mode"] == METHODS[name], "mode")
        index = row["budget"], name, row["anchor"]
        require(index not in runs, "duplicate run")
        runs[index] = row["plan"]
    roster = {(b, name, a) for b in BUDGETS for name in METHODS
              for a in (GOALS if name.startswith(("H", "N")) or name == "triple" else [0])}
    require(set(runs) == roster, "runs roster")

    library = Counter()
    seen = set()
    for row in data["library"]:
        group = row["budget"], row["mode"]
        key = group, tuple(row["utilities"])
        require(row["name"] == "classes" and row["anchor"] == 3 and key not in seen, "classes")
        seen.add(key)
        library[group] += 1
    require(library == LIBRARY_SIZE, "library size")

    source = set()
    for law in ("N", "H0", "H2", "U"):
        uniform = law == "U"
        basis = runs[3, law + "safe", 0 if uniform else 3]
        for a in ([0] if uniform else GOALS):
            plan = basis if uniform else convert(basis, a)
            source.add(str(plan))
            for b in BUDGETS:
                require(runs[b, law + "safe", a] == runs[b, law + "R", a] == plan, "I16 mapping")
    old = {}
    for row in data["legacy"]:
        index = row["mode"], row["anchor"]
        require(row["name"] == "legacy" and row["budget"] == OLD[row["mode"]], "legacy")
        require(index not in old, "duplicate legacy")
        old[index] = str(row["plan"])
    require(set(old) == {(m, i) for m in OLD for i in range(len(source))}, "legacy indices")
    require({old["original_safe", i] for i in range(len(source))} == source, "legacy trees")
    for i in range(len(source)):
        require(old["original_safe", i] == old["original_repeat", i], "legacy pair")
    return len(source)


def summarize(data):
    groups = {}
    for family, rows in data.items():
        for number, row in enumerate(rows):
            key = row["name"] if family == "runs" else row["mode"]
            label = f"{family}/{row['budget']}/{key}"
            c = groups.setdefault(label, Counter())
            try:
                audit(row, c)
            except ValueError as exc:
                raise ValueError(f"{family}[{number}]: {exc}") from exc
    for label, c in groups.items():
        family, budget, name = label.split("/")
        b = int(budget)
        c["false"] = c["paths"] - c["correct"] - c["refused"]
        c["by_e"] = [c.pop(f"correct_{e}", 0) for e in range(b + 1)]
        c["assigned"] = [c.pop(f"assigned_{e}", 0) for e in range(b + 1)]
        c["lengths"] = [c.pop(f"length_{t}", 0) for t in range(b + 1)]
        if family != "legacy":
            require(c["assigned"] == [15 * c["plans"]] * (b + 1), "assignment count")
            require(c["mass"] == 30 * b * c["plans"], "denominator")
            c["min_e"] = min(c["by_e"])
        for key in ("correct", "refused", "weighted_correct", "unused", "flipped", "worlds",
                    "unasked_worlds", "possible_edges", "impossible_edges"):
            c.setdefault(key, 0)
    return groups


def compare(groups, maxima):
    for b in (3, 4):
        for method in ("mean", "fixed"):
            scope = "trees" if method == "mean" else "lists"
            bounds = maxima[f"{scope}/{b}"]
            require(groups[f"runs/{b}/{method}"]["weighted_correct"] == bounds["M"], "M witness")
            witness = "tree_G" if method == "mean" else "fixed_G"
            require(groups[f"runs/{b}/{witness}"]["G"] == bounds["G"], "G witness")
        triple = groups[f"runs/{b}/triple"]
        require(triple["correct"] == 15 * (b + 1) and triple["weighted_correct"] == 30 * b,
                "control triple")
    winner = groups["runs/4/mean"]
    competitors = [name for name in METHODS if name not in ("mean", "tree_G", "fixed_G")]
    for name in competitors:
        rival = groups[f"runs/4/{name}"]
        require(winner["weighted_correct"] * rival["mass"] >
                rival["weighted_correct"] * winner["mass"], "comparison")


def decode(source):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "duplicate key")
        return obj

    def types(x):
        if type(x) is dict:
            for v in x.values():
                types(v)
        elif type(x) is list:
            for v in x:
                types(v)
        else:
            require(type(x) in (str, int), "type")

    raw = gzip.decompress(source.read_bytes()).decode("utf-8")
    data = json.loads(raw, object_pairs_hook=unique)
    types(data)
    return data


def recount(directory):
    maxima = {}
    for b in (3, 4):
        maxima[f"trees/{b}"] = trees(b)
        maxima[f"lists/{b}"] = lists(b)
    data = decode(directory / "plans.json.gz")
    n = inventory(data)
    groups = summarize(data)
    compare(groups, maxima)
    mutations = controls(data["runs"])
    keys = ("plans", "paths", "events", "correct", "refused", "false", "worlds",
            "unasked_worlds", "possible_edges", "impossible_edges", "clean", "flipped", "unused")
    totals = {k: sum(c[k] for c in groups.values()) for k in keys}
    return dict(totals=totals, maxima=maxima, groups=groups, rejected=mutations, old_trees=n)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("new_json", type=Path)
    args = parser.parse_args()
    result = recount(args.raw)
    with args.new_json.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(result, out, sort_keys=True, ensure_ascii=False,
                  separators=(",", ":"), allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main()
