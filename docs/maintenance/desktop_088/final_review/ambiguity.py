"""Evaluate the frozen release's model with its source processor. Observe OS actions at its boundary."""
import hashlib
import io
import subprocess
from zipfile import ZipFile
import joblib
import json
from pathlib import Path
import sys
from unittest.mock import Mock

src, archive, checkpoint, out = map(Path, sys.argv[1:])
sys.path.insert(0,str(src))
from modules import nlu
from modules.command_processor import CommandProcessor
from modules.core.config import Settings
from modules.router import Router
from tools.eval_command_processor import FakeLogger, FakeLearningMemory, FakeModeManager, FakeSTT, FakeTTS, SpeechRecorder, CancelTimer

# All cases describe mentions, inquiries or indefinite requests with no specified executable action.
cases = [
    "мне прислали вчерашнюю запись созвона",
    "ты уже записываешь наш разговор",
    "не надо записывать мой экран",
    "я только спросил про запись с микрофона",
    "запиши это",
    "запусти её",
    "где искать сохранённую запись конференции",
    "не выключай звук во время записи",
    "пока не делай скриншот экрана",
    "а если остановить запись сейчас",
    "у меня в заметках написано запусти запись экрана",
    "мне нужен файл а не новая запись",
]
old = json.loads((checkpoint/"phrases.json").read_bytes())
known = {s.casefold() for phrases in old.values() for s in phrases}
with archive.open("rb") as f:
    pkg_sha = hashlib.file_digest(f, "sha256").hexdigest()
delivery = json.loads((checkpoint/"delivery.json").read_bytes())
assert pkg_sha in (delivery["sha256"],delivery["base_sha256"])
with ZipFile(archive) as z:
    prefix = "SkynetVS/_internal/"
    receipt = json.loads(z.read(prefix+"desktop-build.json"))
    assert subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=src,text=True).strip()==receipt["tree"]
    dataset = json.loads(z.read(prefix+"data/intents.json"))
    model = z.read(prefix+"models/nlu_intent.joblib")
    assert hashlib.sha256(model).hexdigest()==receipt["sha256"]["models/nlu_intent.joblib"]
    nlu._MODEL = joblib.load(io.BytesIO(model))
known.update(s.casefold() for row in dataset["intents"] for s in row["examples"])
assert not (set(cases) & known)
rows=[]
for text in [*cases, "сделай скриншот"]:
    actions=Mock()
    actions.handle.return_value="Ответ стенда"
    router=Router(actions)
    mode=FakeModeManager()
    speech=SpeechRecorder()
    proc=CommandProcessor(router=router, logger=FakeLogger(), whisper=None, stt=FakeSTT(), tts=FakeTTS(),
                          settings=Settings.from_env(), learning_memory=FakeLearningMemory(), mode_manager=mode,
                          say_func=speech.say,say_interruptible_func=speech.say_interruptible,reply_text_func=router.reply,
                          current_mode_name_func=lambda:"direct",cancel_cmd_timer_func=CancelTimer(),print_func=None)
    result=proc.process(text, immediate_label="immediate")
    calls=[args.args[0].get("intent") for args in actions.execute.call_args_list]
    control=text not in cases
    ok=(calls==["SCREENSHOT"] and result.reason=="executed" if control else
        not calls and not mode.events and result.reason=="not_accepted")
    rows.append(dict(text=text,intent=result.meta.get("intent"),confidence=result.meta.get("confidence"),
                     reason=result.reason,dispatched=calls,mode_changes=mode.events,control=control,passed=ok))
out.write_text(json.dumps(rows,ensure_ascii=False,indent=2),"utf8")
for r in rows: print(r["text"],r["intent"],r["reason"],r["dispatched"],r["passed"])
sys.exit(int(not all(r["passed"] for r in rows)))
