"""Verify complete I16 reruns, aggregate proof ablations and print the matched table."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys


def load(root, name):
    return json.loads((root / name).read_bytes())


def check(root, other):
    if not __debug__ or root.samefile(other):
        raise ValueError("use two distinct clean runs, without -O")
    atlas = load(root, "atlas16.json")
    summary = load(root, "summary16.json")
    chunks = load(root, "chunks16.json")
    assert atlas["chunks"] == chunks and len(chunks) == 48
    assert sha256((root / "atlas16.json").read_bytes()).hexdigest() == summary["atlas_sha256"]
    assert summary["sources"] == load(root, "sources16.json")
    assert atlas["methods"] == summary["methods"]
    targets = [part["name"] for part in chunks] + [
        "atlas16.json", "summary16.json", "chunks16.json", "sources16.json"]
    assert len(set(targets)) == 52
    for name in targets:
        assert (root / name).read_bytes() == (other / name).read_bytes(), name
    # In the three main columns, count certificates and the effect of deleting each bit.
    data = struct.Struct("<14sIII" + str(summary["record_size"] - 26) + "x")
    counts = {(g, m): Counter() for g in "SRF" for m in "MNL"}
    for i, block in enumerate(chunks):
        g = "SRF"[i // 16]
        assert (block["group"], block["start"], block["n"]) == (g, (i % 16) * 8192, 8192)
        packed = (root / block["name"]).read_bytes()
        assert sha256(packed).hexdigest() == block["sha256"]
        raw = gzip.decompress(packed)
        assert sha256(raw).hexdigest() == block["raw_sha256"]
        assert len(raw) == 8192 * data.size
        for row, m, n, li in data.iter_unpack(raw):
            goal = row[13]
            for name, encoded in (("M", m), ("N", n), ("L", li)):
                proof_id = encoded >> 16
                path = atlas["leaves"][proof_id]
                qs, bits, groups, answer = path
                assert not answer or answer == goal
                route = atlas["routes"][encoded & 65535]
                assert atlas["plans"][route[-1]][2][atlas["hypotheses"].index(goal)] == proof_id
                counts[g, name][proof_id] += 1
    stats = {}
    for (g, m), counter in counts.items():
        total = Counter()
        for leaf_id, count in counter.items():
            qs, bits, candidates, answer = atlas["leaves"][leaf_id]
            proof = atlas["proofs"][leaf_id]
            if not answer:
                assert proof is None
                continue
            bases, essential, depth, extra = proof
            total["proved"] += count
            total["one"] += len(qs) * count
            total["lost"] += len(essential) * count
            total["many"] += int(len(bases) > 1) * count
            total["multi_erasure"] += int(depth > 1) * count
            total["unsafe"] += int(bool(extra)) * count
        assert total["proved"] == summary["groups"][g]["rows"][m]["proved"]
        stats[g, m] = total
    return summary, stats


def matrix(summary, stats):
    yield "# I14 · лабораторный I16 · все одношаговые назначения"
    yield ""
    yield ("[Регистрация](i16-protocol.md) · [Результаты](i16-results.md) · "
           "[Счёт и интервалы](summary16.json) · [Опись частей](chunks16.json)")
    yield ""
    yield ("В каждой строке по 131 072 назначения в группе, включая пропуски метки и отказы. "
           "Стоимость включает запрос регистра. Вопросы — только обращения к миру. "
           "Выигрыши и потери сравнивают доказательства с базой в той же строке. "
           "Непоказанные миры даны в формате «покрыто / назначено» по всем курсам. "
           "Число верных прогнозов по всем мирам равно числу доказанных пар × 64 "
           "при нуле ошибочных подтверждений.")
    for g in "SRF":
        yield ""
        yield f"## {g}"
        yield ""
        yield "| Метод | Верно | Ошибка | Отказ | Вопросы | Стоимость | Непоказанные миры | База | Выигрыш | Потеря |"
        yield "|---|---:|---:|---:|---:|---:|---:|---|---:|---:|"
        for name in summary["methods"]:
            r = summary["groups"][g]["rows"][name]
            yield (f"| {name} | {r['proved']} | {r['wrong']} | {r['refused']} | {r['questions']} "
                   f"| {r['cost']} | {r['unseen_proved']} / {r['unseen']} | {r['base']} "
                   f"| {r['wins']} | {r['losses']} |")
    yield ""
    yield "## Удаление свидетельств и расширение поддержки"
    yield ""
    yield ("Учтены все положительные назначения по трём основным планам. "
           "Одно удаление — повтор без одного оплаченного ответа. Подсчитаны случаи, "
           "где такое удаление лишает доказательства. Следующие столбцы считают листы "
           "с несколькими минимальными основаниями, с необходимостью удалить не менее двух "
           "ответов и с хотя бы одной совместимой тройкой.")
    yield ""
    yield "| Группа | Метод | Выдано | Одно удаление | Утрата | Оснований >1 | Нужно ≥2 | Совместима тройка |"
    yield "|---|---|---:|---:|---:|---:|---:|---:|"
    for (g, m), c in stats.items():
        yield (f"| {g} | {m} | {c['proved']} | {c['one']} | {c['lost']} | {c['many']} "
               f"| {c['multi_erasure']} | {c['unsafe']} |")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("matrix16.py RUN_A RUN_B")
    report = matrix(*check(Path(sys.argv[1]), Path(sys.argv[2])))
    sys.stdout.buffer.write(("\n".join(report) + "\n").encode("utf-8"))
