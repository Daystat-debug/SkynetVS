"""R39. Inject one failure into each Qt save path, inside a disposable directory."""
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from PySide6.QtWidgets import QPushButton
from skynet import desk
from skynet.profile import check


def exercise(view, stand):
    profile = view.host.profile
    previous = (profile.path/"settings.json").read_bytes()
    active = view.options.copy(), view.port.sites
    controls = view.widgets
    controls["city"].setText("Минск")
    controls["network"].setChecked(True)
    view.sites.setText("test.example.org")
    controls["capture"].setChecked(True)
    controls["quality"].setCurrentIndex(1)
    results = {}
    for page, title, label in ((3,"Сохранить",view.saved), (1,"Применить",view.recording_saved)):
        view.select(page)
        button = next(b for b in view.findChildren(QPushButton) if b.text()==title and b.isVisible())
        rows = results[title] = {}
        for case in ("create","collision","write","flush","fsync","replace","locked","substitute"):
            with tempfile.TemporaryDirectory(dir=stand) as folder, patch.object(profile,"path",Path(folder)):
                target = profile.path/"settings.json"
                target.write_bytes(previous)
                foreign = profile.path/"settings.neighbor.tmp"
                foreign.write_bytes(b"keep")
                label.clear()
                rows[case] = failure(button, label, target, case)
                check(target.read_bytes()==previous and foreign.read_bytes()==b"keep" and
                      (view.options,view.port.sites)==active, "save side effect "+case)
                check(controls["city"].text()=="Минск" and controls["network"].isChecked() and
                      view.sites.text()=="test.example.org" and controls["capture"].isChecked() and
                      controls["quality"].currentData()==1, "save lost input "+case)
    return results


def verify(results):
    expected = dict(create="clean", collision="preserved", write="clean", flush="clean",
                    fsync="clean", replace="clean", locked="reported", substitute="reported")
    check(results=={"Сохранить":expected, "Применить":expected}, "settings cleanup")


def failure(button, label, target, case):
    tmp = target.with_suffix(".trial.tmp")
    if case=="collision":
        tmp.write_bytes(b"keep")
    original = Path.open
    injected = []

    def fail(*args):
        injected.append(case)
        raise OSError(case)

    with ExitStack() as stack:
        stack.enter_context(patch.object(desk,"token",return_value="trial"))

        @contextmanager
        def opening(path, mode="r", **kwargs):
            if path==tmp and case=="create":
                fail()
            with original(path,mode,**kwargs) as stream:
                if path==tmp and case in ("write","flush"):
                    stream.write("partial")
                    stack.enter_context(patch.object(stream,case,side_effect=fail))
                yield stream

        def reject(source, dest):
            if source!=tmp or dest!=target or case not in ("replace","locked","substitute"):
                raise AssertionError("unexpected replace")
            if case=="locked":
                stack.enter_context(original(tmp,"rb"))
            if case=="substitute":
                tmp.rename(tmp.with_suffix(".moved"))
                tmp.write_bytes(b"keep")
            fail()

        stack.enter_context(patch.object(Path,"open",opening))
        stack.enter_context(patch.object(os,"replace",reject))
        if case=="fsync":
            stack.enter_context(patch.object(os,"fsync",side_effect=fail))
        button.click()
    check((injected or case=="collision") and "Ошибка сохранения" in label.text(),"save feedback "+case)
    if case in ("collision","substitute"):
        check(tmp.read_bytes()==b"keep", "foreign file "+case)
    if "временн" in label.text():
        check(tmp.exists(), "spurious cleanup warning")
        return "reported"
    if case=="collision":
        return "preserved"
    return "left" if tmp.exists() else "clean"
