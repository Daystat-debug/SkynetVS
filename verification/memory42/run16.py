"""I16 matched open study. Run with CPython 3.12 -I -S -B -X utf8."""
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from math import comb, log, prod, sqrt
from pathlib import Path
from statistics import median
from struct import Struct
from time import perf_counter
import gzip
import json
import sys

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE))

from atlas16 import Atlas, COVER, ERRORS, H, METHODS, PAID, WORK
from plan16 import A, B
from truth16 import N, alternate, sample, signal

BATCH = 8192
GROUPS = "SRF"
RECORD = Struct("<14s" + "I" * len(METHODS))
PERCENT = sqrt(2 * log(120) / N)
COMPARE = {k + suffix: k + "N" for k in ("in", "over", "source", "history", "fallback")
           for suffix in "MC"}
BASE = tuple(METHODS.index(COMPARE.get(method, "N")) for method in METHODS)
CONTROLS = ("primary", "zero", "one", "random", "late", "shuffle", "source", "history")
GRID = tuple(f"g{q}_{e}" for q in COVER for e in ERRORS)
EXPECTED = (Fraction(3327276317192846177315963, 5867328398469120000000000),
            Fraction(6652893964820005286359243, 11734656796938240000000000),
            Fraction(3779110963212680805731, 6667418634624000000000))
NEUTRAL = Fraction(89, 176)


def digest(data):
    return sha256(data).hexdigest()


def write(path, obj):
    data = (json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
            + "\n").encode("ascii")
    with path.open("xb") as file:
        file.write(data)
    return digest(data)


def preflight(atlas):
    """Sum actual plans over the 45 histograms, 2 laws, both messages and 15 targets."""
    expected = []
    for group in GROUPS:
        total = [0] * 5
        for (a, c), info in atlas.cards.items():
            if a != 3 or sum(c) != 8:
                continue
            paths = comb(8, c[0]) * comb(8 - c[0], c[1]) * 6**c[0] * 8**c[1]
            for old, prior in enumerate((A, B)):
                mass = paths * prod(w**k for w, k in zip(prior, c))
                for law in ((old, old) if group == "S" else
                            (1 - old, 1 - old) if group == "F" else (0, 1)):
                    for flip, times in ((0, 4), (1, 1)):
                        flag = old ^ law ^ flip
                        routes = (info["m"][flag], info["n"], info["li"][flag],
                                  atlas.oracle[a, law], info["cond"][flag])
                        for j, r in enumerate(routes):
                            total[j] += mass * times * atlas.mass(r, law)
        values = [Fraction(x, 20 * 1320**9) for x in total]
        assert values[0] == EXPECTED[len(expected)] and values[1] == NEUTRAL
        assert values[3] == Fraction(119, 176)
        expected.append(dict(zip(("M", "N", "L", "law", "g100_20C"), map(str, values))))
    assert sum(atlas.won[p >> 16] for p in atlas.paths[atlas.blind]) == 6
    return dict(zip(GROUPS, expected))


def generate():
    data = {}
    strata = {h: [] for h in H}
    for group in GROUPS:
        rows = []
        for i in range(N):
            pairs, old, new, noise, cover, goal = sample(group, i)
            row = bytes((*pairs, old, new, noise, cover, goal))
            alt = bytes(alternate(group, i, pairs[-1]))
            rows.append((row, alt))
            key = sha256(f"i16.shuffle.v1/{group}/{i}".encode("ascii")).digest()
            strata[pairs[-1]].append((key, group, i, signal(old, new, noise)))
        data[group] = rows
    shuffled = {g: bytearray(N) for g in GROUPS}
    for bucket in strata.values():
        bucket.sort()
        assert len(bucket) > 1
        for pos, (_, group, i, _) in enumerate(bucket):
            shuffled[group][i] = bucket[(pos + 1) % len(bucket)][3]
        assert sum(shuffled[g][i] for _, g, i, _ in bucket) == sum(r[3] for r in bucket)
    return data, shuffled


def grid_messages(change, noise, cover):
    flags = tuple(change ^ int(noise < e) for e in ERRORS)
    return tuple(flags if cover < q else (2,) * len(ERRORS) for q in COVER)


def paired(wins, losses):
    diff = (wins - losses) / N
    se = sqrt(max(0, (wins + losses) / N - diff**2) / (N - 1))
    return dict(wins=wins, losses=losses, delta=diff,
                paired=[diff - 1.96 * se, diff + 1.96 * se])


class Tally:
    def __init__(self):
        self.rows = [[0] * 5 for _ in METHODS]
        self.signals = [[0] * 6 for _ in CONTROLS + GRID]
        self.extra = Counter()
        self.conditional = 0

    def labels(self, change, bits, grid):
        # For unchanged and changed respectively, messages 0, 1, missing.
        cells = (*bits, *grid[0], *grid[1], *grid[2], *grid[3])
        offset = 3 * change
        for counters, value in zip(self.signals, cells, strict=True):
            counters[offset + value] += 1

    def account(self, atlas, new, ids, paths, goal):
        states = [p >> 16 for p in paths]
        answers = [atlas.leaves[j][3] for j in states]
        proved = [int(h == goal) for h in answers]
        for j, counter in enumerate(self.rows):
            hit = proved[j]
            n = atlas.price[states[j]]
            counter[0] += hit
            counter[1] += n
            counter[2] += hit * n
            counter[3] += hit * (1 - proved[BASE[j]])
            counter[4] += int(bool(answers[j]) and not hit)
        self.extra["fixed_wins"] += proved[0] * (1 - proved[2])
        self.extra["fixed_losses"] += (1 - proved[0]) * proved[2]
        self.conditional += atlas.margin[ids[0], new]

    def finish(self, group):
        values = {}
        for j, name in enumerate(METHODS):
            proved, questions, shown, wins, wrong = self.rows[j]
            register = N if name in PAID else 0
            losses = self.rows[BASE[j]][0] - proved + wins
            values[name] = dict(n=N, proved=proved, refused=N - proved - wrong, wrong=wrong,
                                questions=questions, register=register, cost=questions + register,
                                unseen=64 * N - questions, unseen_proved=64 * proved - shown,
                                base=METHODS[BASE[j]], wins=wins, losses=losses)
        m = values["M"]
        primary = paired(m["wins"], m["losses"])
        fixed = paired(self.extra["fixed_wins"], self.extra["fixed_losses"])
        oracle = EXPECTED[GROUPS.index(group)] - NEUTRAL
        composition = Fraction(self.conditional, 1320 * N)
        diff = primary["delta"]
        lower, upper = diff - PERCENT, diff + PERCENT
        primary.update(simultaneous=[lower, upper], expected=str(oracle),
                       conditional=str(composition), composition_shift=float(composition - oracle),
                       goal_residual=diff - float(composition), in_interval=lower <= oracle <= upper,
                       passed=(100 * (m["wins"] - m["losses"]) >= 5 * N and lower > 0
                               if group == "S" else lower >= -0.02))
        assert all(sum(x) == N for x in self.signals)
        return dict(rows=values, primary=primary, fixed=fixed, counts=dict(self.extra),
                    signals=dict(zip(CONTROLS + GRID, self.signals)))

def process(row, alt, shuffled, atlas, tally):
    pairs = tuple(row[:9])
    old, new, noise, cover, goal = row[9:]
    a = pairs[-1]
    change = old ^ new
    bit = signal(old, new, noise)
    random, delayed = int(cover < 50), int(cover < 20)
    directed = change ^ int(old == 0 and noise < 40)
    grid = grid_messages(change, noise, cover)
    # Restore a prior version from the independent initial observations, never the current goal.
    evidence = tuple(atlas.recovered[h] for h in pairs)
    assert evidence == pairs
    ids, same_names, same_alt = atlas.forecast(
        pairs, bit, independent=random, delayed=delayed, shuffled=shuffled,
        other_prefix=tuple(alt), directed=directed, grid=grid, replacement=evidence[4])
    ids[4] = atlas.oracle[a, new]
    assert ids[METHODS.index("g100_20M")] == ids[0]
    assert all(ids[METHODS.index(name)] == ids[1] for name in ("missing", "no_meta", "no_prefix"))
    assert all(ids[METHODS.index(name)] == ids[0] for name in ("static", "restore", "relabel"))
    # Select only the actual path after the full vector of commitments is fixed.
    paths = list(map(atlas.tables[H.index(goal)].__getitem__, ids))
    tally.account(atlas, new, ids, paths, goal)
    tally.extra["same_names"] += same_names
    tally.extra["same_alternate"] += same_alt
    tally.extra["restored_versions"] += len(evidence)
    repeat = any(x == y for x, y in zip(pairs, pairs[1:]))
    tally.labels(change, (bit, 0, 1, random, delayed, shuffled, directed, bit if repeat else 2), grid)
    return RECORD.pack(row, *paths)


def assess(output):
    if not __debug__:
        raise RuntimeError("run without -O")
    output.mkdir()
    sources = {f: digest((HERE / f).read_bytes())
               for f in ("plan16.py", "atlas16.py", "truth16.py", "run16.py")}
    write(output / "sources16.json", sources)
    started = perf_counter()
    atlas = Atlas()
    exact = preflight(atlas)
    compiled = perf_counter()
    data, shuffled = generate()
    ready = perf_counter()
    chunks, timings, groups = [], [], {}
    for group in GROUPS:
        tally = Tally()
        raw_truth, raw_alt = sha256(), sha256()
        for start in range(0, N, BATCH):
            block = data[group][start:start + BATCH]
            raw_truth.update(b"".join(row for row, _ in block))
            raw_alt.update(b"".join(alt for _, alt in block))
            begin = perf_counter()
            raw = b"".join(process(row, alt, shuffled[group][i], atlas, tally)
                           for i, (row, alt) in enumerate(block, start))
            timings.append(perf_counter() - begin)
            assert len(raw) == BATCH * RECORD.size
            packed = gzip.compress(raw, compresslevel=6, mtime=0)
            name = f"{group}{start // BATCH:02}.gz"
            with (output / name).open("xb") as file:
                file.write(packed)
            chunks.append(dict(group=group, start=start, n=BATCH, name=name,
                               sha256=digest(packed), raw_sha256=digest(raw)))
        result = tally.finish(group)
        result.update(sha256_14B=raw_truth.hexdigest(), sha256_alternate_9B=raw_alt.hexdigest())
        groups[group] = result
        print(group, N, "assigned", flush=True)
    atlas_hash = write(output / "atlas16.json", atlas.contents(chunks))
    summary = dict(schema="i16.first.v1", groups=groups, exact=exact, work=WORK,
                   methods=METHODS, atlas_sha256=atlas_hash, record_size=RECORD.size,
                   states=dict(leaves=len(atlas.leaves), plans=len(atlas.plans),
                               routes=len(atlas.routes), positive=sum(atlas.won)),
                   bound=PERCENT, sources=sources,
                   primary_pass=all(v["primary"]["passed"] for v in groups.values()) and
                   not any(row["wrong"] for v in groups.values() for row in v["rows"].values()))
    write(output / "summary16.json", summary)
    write(output / "chunks16.json", chunks)
    write(output / "times16.json", dict(
        python=sys.version, compile=compiled - started, generate=ready - compiled,
        total=perf_counter() - started, parts=timings,
        median=median(timings), p95=sorted(timings)[45]))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("run16.py NEW_DIRECTORY")
    assess(Path(sys.argv[1]))
