"""Opt-in text subset of existing trials. Keep even historical Qt processes off devices."""
from contextlib import closing, ExitStack, nullcontext
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
import wave
import zipfile

ROOT = Path(__file__).resolve().parents[2]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
mode, stand, *old = sys.argv[1:]
stand = Path(stand).resolve(strict=True)
source = Path(old[0]) if old else ROOT / "src"
sys.path[:0] = [str(source), str(ROOT / "verification")]

from PySide6.QtWidgets import QApplication
from skynet import desk, profile
from skynet.assets import Assets
from skynet.native import Windows
from skynet.profile import check


def prior(directory, revision, scenario):
    """Same pinned src as addresses.pinned_ui, plus child profile and device isolation."""
    raw = subprocess.check_output(["git", "archive", "--format=zip", revision, "src"], cwd=ROOT)
    with tempfile.TemporaryDirectory(dir=directory) as work:
        with zipfile.ZipFile(BytesIO(raw)) as z:
            z.extractall(work)
        return json.loads(subprocess.check_output(
            [sys.executable, "-I", "-B", "-X", "utf8", __file__, scenario, stand, Path(work) / "src"],
            timeout=45))


def audio_stub(_):
    return "SKIPPED: no decoder, synthesis or devices"


def injected_probe(app, assets):
    """Use main's dialogs and storage assertions with explicitly substituted speech."""
    from skynet.main import agenda_probe, revision_probe, owners_probe
    from agenda import fixture, START
    buf = BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        wav.writeframes(b"\x01\x00" * 3200)
    transcripts = ["отмени напоминание про хлеб", "номер два", "отмени напоминание про чай"]
    with closing(fixture(assets, [START])) as host:
        owners = owners_probe(host)
    with patch.object(desk.Speech, "load"), patch.object(desk.Speech, "render", return_value=buf.getvalue()), \
            patch.object(desk.Speech, "utterance", side_effect=transcripts) as fake:
        agenda = agenda_probe(app, assets)
        revision = revision_probe(app, assets)
        check(fake.call_count == len(transcripts) and revision["injected"], "substitution")
    return dict(agenda=agenda, revision=revision, owners=owners, injected_text=transcripts,
                audio="Synthetic 200 ms PCM placeholder. ALL transcripts injected. No ASR or TTS.")


def run(app, assets, work):
    import agenda
    if mode == "agenda":
        return agenda.trial(app, assets)
    if mode == "diagnose":
        return injected_probe(app, assets)
    import revision_trials
    if mode == "revision":
        return revision_trials.trial(app, assets)
    import addresses
    from skynet import applications, background
    check(mode == "experience", "mode")
    with patch.object(addresses, "pinned_ui", prior), patch.object(agenda, "audio", audio_stub), \
            patch.object(revision_trials, "audio", audio_stub), \
            patch.object(background, "apartment", nullcontext), \
            patch.object(applications, "package_windows", return_value=[]):
        a = agenda.trials(app, assets, work)
        r = revision_trials.trials(app, assets, work)
    check(len(a["current"]) == len(a["previous"]) == 13 and len(a["guards"]) == 9
          and len(a["selection"]["rejected"]) == 16 and len(r["guards"]) == 15
          and len(r["cases"]["dialogs"]) == 4 and r["current"][2] == 300, "coverage")
    previous = json.loads((ROOT / "docs/desktop/evidence/experience.json").read_bytes())
    for name, actual in (("agenda", a), ("revision", r)):
        expected = previous[name]
        expected["audio"] = audio_stub(None)
        check(actual == expected, "non-audio regression: " + name)
    return dict(agenda=a, revision=r, winrt="apartment stub, no window inventory", matched_non_audio=True)


def main():
    check(profile.LAB in stand.parents and Path(desk.__file__).is_relative_to(source), "isolation")
    app = QApplication([])
    with tempfile.TemporaryDirectory(dir=stand / "tmp") as directory, ExitStack() as stack:
        work = Path(directory)
        (work / "assets").mkdir()
        assets = Assets(work / "assets")
        stack.enter_context(patch.object(profile, "LAB", work))
        stack.enter_context(patch.object(desk, "input_devices", return_value=[]))
        stack.enter_context(patch.object(desk.output, "snapshot", side_effect=ValueError("no devices")))
        stack.enter_context(patch.object(desk.win32, "windows", return_value=[]))
        dispatch = stack.enter_context(patch.object(Windows, "execute", side_effect=AssertionError("dispatch")))
        result = run(app, assets, work)
        check(not dispatch.called and not {"vosk", "sounddevice"}.intersection(sys.modules), "external call")
    if old:
        print(json.dumps(result))
        return
    path = stand / ("i06-" + mode + "-" + profile.token() + ".json")
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(dict(subset=mode, devices=False, dispatch=False, **result), f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("I06", mode, "text subset only. No ASR, TTS or devices.", path)


if __name__ == "__main__":
    main()
