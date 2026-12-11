"""Additional schedules on the unmodified A2. Uses only virtual timer databases."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys
import threading

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parent / "architecture_a2")]
from bench import Rig, Turn, SCOPE
from skynet_v2.host import compose
from skynet_v2.journal import Journal
from skynet_v2.outbox import owned_output

TEXT = "поставь таймер на пять минут"


def exercise(path, point, guarded):
    path.mkdir()
    rig = Rig(path, create=True)
    ready, resume = threading.Event(), threading.Event()
    queued = []
    observed = False

    def stop():
        ready.set()
        if not resume.wait(10):
            raise TimeoutError()

    def step(name):
        nonlocal observed
        if name == "before_speech":
            observed = True
        if name == point:
            stop()

    class Read:
        def read(self):
            value = rig.witness.read()
            if observed and point == "last_read":
                stop()
            return value

    def put(boot, epoch, text):
        queued.append([boot, epoch, text])

    send = owned_output(rig.log, put) if guarded else lambda t: put(rig.log.boot, rig.input.epoch(), t)
    first, control = compose(rig.log, "one", rig.device, Read(), rig.device.now, send, step=step)
    original = Turn("e", "one", first.epoch(), 1030, TEXT)
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(first.submit, original)
        if not ready.wait(10):
            raise TimeoutError(point)
        try:
            journal = Journal(path / "journal.db", SCOPE)
            second, current = compose(journal, "two", rig.device, rig.witness, rig.device.now, lambda _: None)
            cut = rig.snapshot()
        finally:
            resume.set()
        prior = task.result()
    retired = first.submit(original)
    foreign = second.submit(original)
    snapshot = rig.snapshot()
    current.close()
    control.close()
    if (retired["code"] != "inactive_host" or foreign["code"] != "invalid_turn"
            or len(snapshot["calls"]) != int(point != "armed")
            or bool(queued) != (point == "last_read" and not guarded)):
        raise ValueError(point)
    return dict(point=point, guarded=guarded, cut=cut, reply=prior, stale=retired, foreign=foreign,
                queued=queued, after=snapshot)


def race(path):
    path.mkdir()
    rig = Rig(path, create=True)
    gate = threading.Barrier(8)
    epoch = rig.input.epoch()

    def run(i):
        gate.wait(10)
        return rig.input.submit(Turn(str(i), "local", epoch, 1030, TEXT))

    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = list(pool.map(run, range(8)))
    after = rig.snapshot()
    rig.app.close()
    if len(after["calls"]) != 1 or sum(a["code"] == "stale_epoch" for a in answers) != 7:
        raise ValueError("race")
    return dict(replies=answers, after=after)


def timer_bridge(path):
    # Test-only rendering. Never turn arbitrary text, an old route, or a label
    # into a capability. A2 still decides and checks all actual effects.
    from skynet_v2.interpret import interpret
    path.mkdir()
    rig = Rig(path, create=True)
    records = []
    for i, (text, reply, fault) in enumerate((
        ("не ставь таймер на пять минут", "", ""),
        ("поставь на пять", "не на пять, на семь минут", ""),
        ("отмени таймер", "", ""),
        ("запусти таймер на 1 час 20 минут", "", "silent"),
    )):
        item = dict(text=text, reply=reply, variants=[], mode="command")
        p = interpret(item)
        effect = p["effect"]
        entry = dict(input=item, proposal=p, snapshot=rig.snapshot())
        if effect:
            skill, value = effect
            if skill not in ("SET_TIMER", "CANCEL_TIMER"):
                raise ValueError(skill)
            cmd = "отмени таймер" if skill == "CANCEL_TIMER" else f"поставь таймер на {value} секунд"
            entry["result"] = rig.execute(i, dict(cmd="send", text=cmd, fault=fault))
            entry["replay"] = rig.execute(i, dict(cmd="duplicate"))
        records.append(entry)
    rig.app.close()
    return records


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    if root.parent.parent != Path("D:/SkynetVS-Lab").resolve(strict=True) or not sys.flags.isolated:
        raise ValueError("lab only")
    root.mkdir()
    rows = [exercise(root / (name + str(flag)), name, flag)
            for name in ("armed", "before_speech", "last_read") for flag in (False, True)]
    print(json.dumps(dict(handoff=rows, bridge=timer_bridge(root / "bridge"),
                          races=[race(root / str(i)) for i in range(12)]), ensure_ascii=False))
