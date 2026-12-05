"""Recalculate the archived measurements without audio devices or Desktop."""

import hashlib
import io
import json
import math
import struct
import wave
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load(name):
    return json.loads((ROOT / name).read_bytes())


def check_level(record, samples, square_sum, peak, clipped):
    assert math.isclose(record["rms"], math.sqrt(square_sum / samples), rel_tol=1e-10)
    assert math.isclose(record["peak"], peak, rel_tol=1e-10)
    assert record["clipped"] == clipped == 0


def main():
    levels = load("levels.json")
    endpoint = levels["30"]["metadata"]["before"]
    with zipfile.ZipFile(ROOT / "audio-evidence.zip") as archive:
        for setting in ("30", "60"):
            result = levels[setting]
            meta = result["metadata"]
            assert meta["before"] == meta["after"] == endpoint
            assert endpoint["scalar"] == 1 and not endpoint["mute"] and not meta["status"]
            raw = archive.read(f"render-{setting}.wav")
            assert hashlib.sha256(raw).hexdigest() == meta["render_sha256"]
            with wave.open(io.BytesIO(raw)) as wav:
                assert wav.getnchannels() == 1 and wav.getsampwidth() == 2
                assert wav.getnframes() == result["render_samples"]
                frames = [n for n, in struct.iter_unpack("<h", wav.readframes(wav.getnframes()))]
            check_level(result["render"], len(frames), sum(n*n for n in frames) / 32768**2,
                        max(map(abs, frames)) / 32768, sum(n in (-32768, 32767) for n in frames))
            blocks = json.loads(archive.read(f"blocks-{setting}.json"))
            assert sum(blocks["samples"]) == result["aligned_frames"]
            channels = result["loopback_channels"]
            check_level(result["loopback"], channels * result["aligned_frames"],
                        sum(map(sum, blocks["sum_squares"])), max(map(max, blocks["peaks"])),
                        sum(map(sum, blocks["rail_samples"])))
        for signal, gains in levels["gain_db"].items():
            for metric, measured in gains.items():
                ratio = levels["60"][signal][metric] / levels["30"][signal][metric]
                assert math.isclose(20 * math.log10(ratio), measured)

        trial = load("window.json")
        for case in trial["cases"]:
            events = case["events"]
            for feed in case["feeds"]:
                if feed["name"] == "acoustic-return.wav":
                    assert feed["sha256"] == trial["physical_capture"]["mic_sha256"]
                else:
                    assert hashlib.sha256(archive.read(feed["name"])).hexdigest() == feed["sha256"]
            assert case["opened"] and case["timeout"] and not case["output_status"]
            mode = case["mode"]
            assert case["probe"] == (mode == "probe")
            intents = [e["meta"]["intent"] for e in events if e["kind"] == "nlu"]
            extensions = [e for e in events if e["kind"] == "cmd_window_extend"]
            if mode in ("direct", "probe"):
                assert intents == [None] and len(extensions) == 1
                assert any(e.get("text") == "слушай" and e["kind"] == "stt_phrase" for e in events)
            elif mode == "user":
                assert intents == ["GREET"] and len(extensions) == 1
            else:
                assert not intents and not extensions
                if mode == "overlap":
                    assert any(e["kind"] == "stt_ignored_after_tts" and e["text"] == "привет" for e in events)
                else:
                    assert [e["text"] for e in events if e["kind"] == "stt_phrase"] == ["скайнет"]
        assert [c["mode"] for c in trial["cases"]] == ["silence", "echo", "direct", "probe", "user", "overlap"]
    print("Сверены уровни 30/60, четыре изменения в дБ и шесть проб окна.")


if __name__ == "__main__":
    main()
