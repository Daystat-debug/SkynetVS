"""Verify the two follow-up receipts offline."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def main():
    model = json.loads((ROOT / "vosk.json").read_bytes())
    assert model["large_cycle"] and model["decoder_gone"] and model["manager_exit"] == 0
    assert model["released"] >= 0.9 * model["decoder_private"]
    assert model["final_settings"] == model["saved_settings"]
    commands = model["commands"]
    assert [row["large_segment"] for row in commands] == [True, False]
    assert all(row["recognized"] == "скайнет привет" and row["entered"] == row["returned"] == 1 for row in commands)
    runtime = [json.loads(line) for line in (ROOT / "vosk-runtime.jsonl").read_bytes().splitlines()]
    segments = [row["stt"]["desktop_large_segment"] for row in runtime if row["kind"] == "stt_diagnostic"]
    assert segments == [True, False]

    acoustic = json.loads((ROOT / "acoustic.json").read_bytes())
    wake, reminder, start, stop, refusal = acoustic["commands"]
    assert all(row["observed"] and row["recognized_card_text"] for row in acoustic["commands"])
    assert wake["step"] == 1 and reminder["reminders"] == [{"expected_text": True, "due_in_seconds": 1200}]
    assert len(start["recorder_pids"]) == 1 and not stop["recorder_pids"]
    assert len(acoustic["videos"]) == 1 and acoustic["videos"][0]["decoded"]
    assert refusal["new_png"] == acoustic["total_png"] == 0 and acoustic["refusal_ui"]
    assert not acoustic["nlu_outside_card"]
    samples = [(s["requested"], s["volume"], s["provider"]) for s in acoustic["samples"]]
    assert samples == [("Светлана", 30, None), ("Светлана", 60, None), ("Руслан", 30, "piper"), ("Руслан", 60, "piper")]
    assert all(s["speed"] == 100 for s in acoustic["samples"])
    assert sum(r["cause"] == "NoAudioReceived" for r in acoustic["provider_failures"]) == 2
    print("Сверены смена модели, пять действий и четыре исхода воспроизведения.")


if __name__ == "__main__":
    main()
