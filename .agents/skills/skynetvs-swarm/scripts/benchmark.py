"""Run with the trusted 0.3.1 scripts directory as the sole argument."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time


def load(where):
    spec = spec_from_file_location("board", where / "board.py")
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sample(mod, n):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "fixture"

        def run(*cmd):
            result = mod.run([str(folder), *cmd])
            if "warning" in result:
                raise RuntimeError(result["warning"])
            return result

        run("init", "Сравнение", "--parallel", "2")
        run("reserve", "a:dev", "b:dev")
        for worker in "ab":
            run("bind", worker, "test-" + worker)
        start = time.perf_counter()
        for i in range(6):
            key = str(i)
            run("add", key, "dev", "Контроль")
            run("claim", "a", key)
            run("submit", "a", key, "1", "Доказательство")
            run("approve", "lead", key, "1", "Сверено")
        elapsed = time.perf_counter() - start
        # Bulk fixture preparation through the normal message handler, one transaction.
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(folder / "board.sqlite3")) as db:
            db.row_factory = sqlite3.Row
            session = mod.Run(db)
            args = mod.parser().parse_args([str(folder), "post", "a", "b", "Событие"])
            for i in range(n):
                args.body = "Номер " + str(i)
                session.execute(args)
            db.commit()
        assert run("status")["unread"] == n
        times = []
        for _ in range(5):
            start = time.perf_counter()
            run("refresh")
            times.append(round(1000 * (time.perf_counter()-start), 3))
        return dict(version=mod.FORMAT, messages=n, writes24_ms=round(elapsed*1000, 3),
                    refresh_ms=times, median_ms=statistics.median(times),
                    html_bytes=(folder / "board.html").stat().st_size)


if __name__ == "__main__":
    base, candidate = load(Path(sys.argv[1])), load(Path(__file__).parent)
    if base.FORMAT != candidate.PREVIOUS:
        raise SystemExit("Expected 0.3.1")
    print(json.dumps([sample(m, n) for n in (10, 3000) for m in (base, candidate)], indent=2))
