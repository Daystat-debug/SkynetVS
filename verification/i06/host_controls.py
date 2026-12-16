"""Replay Host and voice controls without Qt, decoding, OS services or user data."""
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent), str(ROOT / "src")]

from i06.control import client, instant, observation, sandbox
from skynet import profile
from skynet.interface import Console
from skynet.profile import check
import runtime


def voice_and_timer():
    now = [instant({"now": "2026-12-30 14:00:00"})]
    with client(now) as a:
        h = a.host
        b = Console(h)
        q = a.invoke("text", "Поставь таймер на пять")
        old = a.invoke("final", a.invoke("listen")["id"], "секунд")
        check(q["code"] == "ask_unit" and "review" in old, "voice question")
        current = b.invoke("text", "минут", q["nonce"])
        check(current["status"] == "SUCCEEDED" and h.read("TIMER_STATUS")["value"] == 300, "minutes")
        timer = h.world.reader.read()
        plan = b.invoke("text", "Поставь таймер на десять минут")
        late = a.invoke("review", old["review"])
        check(late["code"] == "late_voice" and h.pending[0] == plan["nonce"], "voice")
        refused = a.invoke("text", "да", plan["nonce"])
        spent = b.invoke("approve", plan["nonce"])
        check(plan["code"] == "replace" and refused["code"] == "expired_or_untrusted"
              and spent["code"] == "stale" and not h.pending and h.world.reader.read() == timer, "owner only")
        replacement = b.invoke("text", "Поставь таймер на две минуты")
        accepted = b.invoke("approve", replacement["nonce"])
        again = b.invoke("approve", replacement["nonce"])
        check(accepted["status"] == "SUCCEEDED" and again["code"] == "stale"
              and h.read("TIMER_STATUS")["value"] == 120 and h.world.reader.read().generation == 2, "one replace")
        stop = b.invoke("text", "Отмени таймер")
        check(stop["status"] == "SUCCEEDED" and h.read("TIMER_STATUS")["value"] == 0, "cancel")
        draft = a.invoke("text", "Поставь таймер на 4")
        voice = a.invoke("final", a.invoke("listen")["id"], "секунд")
        a.invoke("cancel")
        withdrawn = a.invoke("review_answer", voice["review"], "минут")
        check(withdrawn["code"] == "late_voice" and not h.answer_slot(draft["nonce"]), "reset")
        return dict(minutes=300, stale_review=late["code"], typed_yes=refused["code"],
                    old_approval=spent["code"], replacement=120, repeat=again["code"],
                    reset=withdrawn["code"], state=observation(a))


if __name__ == "__main__":
    with sandbox(sys.argv[1]):
        new = runtime.record(profile.LAB / "i06rt")
        result = dict(race=runtime.challenge(new), voice=runtime.channel(new))
        original = json.loads(gzip.decompress((ROOT / "docs/desktop/evidence/runtime.json.gz").read_bytes()))
        check(all(value == original[key] for key, value in result.items()), "runtime drift")
        result["console"] = voice_and_timer()
    check(not {"PySide6", "vosk", "sounddevice", "skynet.native"}.intersection(sys.modules), "isolation")
    print(json.dumps(result, indent=2, ensure_ascii=False))
