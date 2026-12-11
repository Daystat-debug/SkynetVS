"""Read-only replay of Desktop 0.8.9. Only stdout leaves this worker."""
import argparse
import ast
from collections import Counter
import contextlib
from datetime import datetime, timedelta, timezone
import hashlib
import json
import io
from pathlib import Path
import random
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundary import ROOT, MODEL_HASH, isolate, load_model, require


def read(name):
    return json.loads((ROOT / name).read_bytes())


def fingerprint():
    names = [ROOT / f for f in ("main.py", "desktop_preview.py", "desktop/cognitive/worker.py",
                                "tools/eval_nlu.py", "tools/eval_nlu_risk_guard.py",
                                "tools/eval_nlu_risk_report.py", "train/train_nlu.py",
                                "docs/maintenance/architecture_v2_01/baseline.json")]
    names += list((ROOT / "modules").rglob("*.py"))
    names += [ROOT / "data" / f for f in ("intents.json", "nlu_training_recipe.json", "say_templates.json")]
    h = hashlib.sha256()
    for path in sorted(names):
        h.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
        h.update(hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).digest())
    return h.hexdigest()


class Clock(datetime):
    elapsed = 0

    @classmethod
    def now(cls, tz=None):
        require(tz is None, "unexpected timezone")
        return cls(2026, 12, 12, 12) + timedelta(seconds=cls.elapsed)

    def timestamp(self):
        return datetime.timestamp(self.replace(tzinfo=timezone(timedelta(hours=3))))


class DialogClock:
    @staticmethod
    def time():
        return Clock.now().timestamp()


def compact(meta):
    return {"intent": meta.get("intent"), "slots": dict(meta.get("slots") or {}),
            "rule": meta.get("_rule"), "confidence": round(float(meta.get("confidence", 0)), 8)}


class Events:
    def __init__(self):
        self.rows = []

    def emit(self, kind, **fields):
        self.rows.append(dict(t=Clock.elapsed, event=kind, **fields))

    def event(self, kind, payload):
        self.emit("log", name=kind)

    def inbox(self, text, meta):
        self.emit("inbox")

    def log_command(self, **kw):
        self.emit("observation", accepted=kw["accepted"], intent=kw["meta"].get("intent"))

    def log_resolver_candidate(self, **kw):
        self.emit("resolver_candidate")

    def log_nlu_hard_case(self, **kw):
        self.emit("hard_case")

    def log_action_failure(self, **kw):
        self.emit("action_failure")

    def say(self, *args):
        self.emit("speech_request", text=args[-1])
        return DialogClock.time()


class Port:
    def __init__(self, events, name):
        self.events = events
        self.name = name

    def handle(self, meta):
        self.events.emit("reply_port", intent=meta.get("intent"))
        return meta.get("say") or "fake"

    def prepare(self, **kwargs):
        self.events.emit("prepare", port=self.name, **kwargs)
        return kwargs

    def execute(self, meta):
        self.events.emit("dispatch", port=self.name, intent=meta["intent"], slots=meta.get("slots"))
        self.events.emit("port_return", observed_effect=None)


class ModelProbe:
    def __init__(self, model, events):
        self.model = model
        self.events = events

    def predict(self, texts):
        labels = self.model.predict(texts)
        self.events.emit("model", label=str(labels[0]))
        return labels

    def predict_proba(self, texts):
        values = self.model.predict_proba(texts)
        self.events.emit("model_score", maximum=round(float(max(values[0])), 8))
        return values

    def __getattr__(self, name):
        return getattr(self.model, name)


def replay(model, plan):
    from modules import command_processor, command_understanding, nlu, dialog_state
    from modules import reminder_datetime_parser
    from modules.actions import Actions
    from modules.core.config import Settings
    from modules.router import Router
    from modules.reply_builder import build_reply_text
    from modules.runtime.mode_manager import ModeManager
    from modules.confirmation_runtime import handle_pending_confirmation_phrase
    from modules.confirmation import is_confirmation_yes, is_confirmation_no

    settings = Settings.from_env()
    events = Events()
    timings, rows = [], []
    original = command_processor.classify_command_outcome

    def classify(meta, decision):
        outcome = original(meta, decision)
        events.emit("decision", outcome=outcome.kind, decision=decision.to_dict(), **compact(meta))
        return outcome

    def predict(text):
        meta = nlu.predict(text)
        events.emit("nlu", text=text, **compact(meta))
        return meta

    class BrokenCapture:
        def make_screenshot(self):
            events.emit("service_error")
            raise RuntimeError("simulated screenshot failure")

    class RestrictedActions(Actions):
        # Only the historical screenshot handler may run. Disable every other handler.
        def __init__(self):
            super().__init__(audio=None, screenshot_service=BrokenCapture())
            self._execute_handlers = {"SCREENSHOT": self._exec_screenshot}
            self._reply_handlers = {"SCREENSHOT": self._reply_screenshot}

        def execute(self, meta):
            require(meta["intent"] == "SCREENSHOT", "unexpected screenshot route")
            events.emit("dispatch", port="screenshot", intent=meta["intent"], slots=meta["slots"])
            super().execute(meta)

    def process(key, text, *, fault=False, follow=None):
        Clock.elapsed = 0
        events.rows = []
        mode = ModeManager()
        router = Router(RestrictedActions() if fault else Port(events, "actions"), settings=settings)
        router._state.last_ts = DialogClock.time()

        def reply(meta):
            if fault:
                return router.reply(meta)
            return build_reply_text(router=router, meta=meta, accept_conf=settings.nlu_accept_conf,
                                    say_conf=settings.nlu_say_conf)

        command = command_processor.CommandProcessor(
            router=router, logger=events, whisper=None, stt=None, tts=None, settings=settings,
            learning_memory=events, mode_manager=mode, say_func=events.say,
            say_interruptible_func=events.say, reply_text_func=reply,
            current_mode_name_func=lambda: "test",
            cancel_cmd_timer_func=lambda: events.emit("cancel_timer"),
            timer_actions=Port(events, "timer"), volume_actions=Port(events, "volume"),
            print_func=None)
        start = time.perf_counter_ns()
        result = command.process(text, immediate_label="window")
        timings.append([key, time.perf_counter_ns() - start])
        events.emit("result", reason=result.reason, pending=mode.has_pending_confirmation(),
                    dictation=mode.is_dictation_mode(), **compact(result.meta))
        if follow:
            Clock.elapsed, phrase = follow
            events.emit("follow", text=phrase)
            if mode.has_pending_confirmation():
                answer = handle_pending_confirmation_phrase(
                    phrase, mode_manager=mode, router=router, learning_memory=events,
                    stt=None, tts=None, say_func=events.say, pick_named_response_func=nlu.pick_named_response,
                    is_confirmation_yes_func=is_confirmation_yes, is_confirmation_no_func=is_confirmation_no,
                    accept_conf=settings.nlu_accept_conf, current_mode_name_func=lambda: "test",
                    extend_cmd_window_func=lambda: events.emit("extend_window"))
            else:
                answer = command.process(phrase, immediate_label="window")
            events.emit("follow_result", reason=answer.reason, pending=mode.has_pending_confirmation())
        rows.append(dict(id=key, text=text, events=events.rows))

    with (patch.object(dialog_state, "time", DialogClock),
          patch.object(reminder_datetime_parser, "datetime", Clock),
          patch.object(nlu, "datetime", Clock),
          patch.object(nlu, "random", random.Random(55)),
          patch.object(nlu, "_MODEL", ModelProbe(model, events)),
          patch.object(command_understanding, "predict", predict),
          patch.object(command_processor, "classify_command_outcome", classify),
          patch("modules.actions.log_exception", side_effect=lambda *a, **k: events.emit("error_log"))):
        for key, text, opts in plan:
            process(key, text, **opts)
    return rows, timings


def training(examples):
    from sklearn.model_selection import check_cv
    weights = read("data/nlu_training_recipe.json")["weights"]
    repeats = {r["normalized_text_sha256"]: r["fit_repeats"] for r in weights}
    extra = [(label, x) for label, x in examples
             for _ in range(repeats.get(hashlib.sha256(x.encode()).hexdigest(), 1) - 1)]
    y, texts = zip(*(examples + extra))
    overlap, folds, indices = set(), [], []
    for train, cal in check_cv(3, y, classifier=True).split(texts, y):
        seen = {texts[i] for i in train}
        shared = [int(i) for i in cal if texts[i] in seen]
        common = {texts[i] for i in shared}
        indices.append({"calibration": cal.tolist(), "overlap": shared})
        folds.append(dict(calibration=len(cal), repeated_rows=len(shared), distinct_repeats=len(common)))
        overlap.update(common)
    return dict(examples=len(examples), weighted=len(texts), calibration_overlap=len(overlap),
                folds=folds), indices


def evaluate(model):
    import sklearn
    from modules import nlu
    from modules.core.config import Settings
    from tools.eval_nlu import TEST_CASES

    baseline = read("docs/maintenance/architecture_v2_01/baseline.json")
    examples = [(k["intent"], x.strip().lower()) for k in read("data/intents.json")["intents"]
                for x in k["examples"]]
    corpus = {x for _, x in examples}
    cases = [ast.literal_eval(node) for node in ast.walk(ast.parse(
        (ROOT / "tools/eval_nlu.py").read_text(encoding="utf-8-sig")))
        if isinstance(node, ast.Dict) and "text" in [getattr(k, "value", "") for k in node.keys]
        and all(not isinstance(k, ast.Name) for k in node.values)]
    require(Counter(c["text"] for c in cases) == Counter(c["text"] for c in TEST_CASES), "case drift")
    from modules import reminder_datetime_parser
    stats, predictions = Counter(), []
    recorded = Events()
    Clock.elapsed = 0
    with (patch.object(reminder_datetime_parser, "datetime", Clock),
          patch.object(nlu, "datetime", Clock),
          patch.object(nlu, "_MODEL", ModelProbe(model, recorded)),
          patch.object(nlu, "random", random.Random(55))):
        for case in cases:
            recorded.rows = []
            text = case["text"]
            x = nlu.predict(text)
            require(x["intent"] == case["intent"], text)
            key = bool(x["intent"]), text in corpus, bool(recorded.rows)
            stats[key] += 1
            predictions.append(dict(text=text, expected=case["intent"], in_train=key[1],
                                    events=recorded.rows, **compact(x)))
    pairs = [p for pair in baseline["pairs"] for p in pair]
    swaps = [p["text"] for p in baseline["swaps"]]
    plan = [(f"pair/{i}", p["text"], {}) for i, p in enumerate(pairs)]
    plan += [(f"swap/{i}", t, {}) for i, t in enumerate(swaps)]
    plan += [("fault", "сделай скриншот", {"fault": True})]
    plan += [(f"eval/{i}", c["text"], {}) for i, c in enumerate(cases)]
    plan += [(f"train/{i}", t, {}) for i, (_, t) in enumerate(examples)]
    plan += [("repeat/early", "включи музыку", {"follow": (1, "повтори")}),
             ("repeat/late", "включи музыку", {"follow": (3600, "повтори")}),
             ("confirm/yes", "очисти корзину", {"follow": (1, "да")}),
             ("confirm/no", "очисти корзину", {"follow": (1, "нет")})]
    rows, timings = replay(model, plan)
    by_id = {r["id"]: r for r in rows}

    def projection(key):
        row = by_id[key]
        result, = [e for e in row["events"] if e["event"] == "result"]
        return dict(text=row["text"], dispatch=[e["intent"] for e in row["events"] if e["event"] == "dispatch"],
                    result=result["reason"], confidence=round(result["confidence"], 3),
                    source=result["rule"] or "model", slots=result["slots"])

    reproduced, folds = training(examples)
    items = [[projection(f"pair/{j}") for j in (i, i+1)] for i in range(0, len(pairs), 2)]
    vectors = model.named_steps["tfidf"].transform(swaps)
    fault = by_id["fault"]["events"]
    failure = [{"speech_request": "tts_request", "service_error": "service_error",
                "error_log": "error_log_calls=1", "result": e.get("reason")}[e["event"]]
               for e in fault if e["event"] in {"speech_request", "service_error", "error_log", "result"}]
    reproduced.update(source="069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba", sklearn=sklearn.__version__,
                      python=sys.version.split()[0], model_sha256=MODEL_HASH,
                      threshold=Settings.from_env().nlu_accept_conf, classes=len(model.classes_),
                      eval_intents_matched=len(predictions), pairs=items,
                      eval_counts=[dict(positive=k[0], in_train=k[1], model_called=k[2], n=n)
                                   for k, n in sorted(stats.items())],
                      negative_dispatch=sum(bool(b["dispatch"]) for _, b in items),
                      swaps=[projection(f"swap/{i}") for i in range(len(swaps))],
                      vector_diff=int((vectors[0] != vectors[1]).nnz), screenshot_failure=failure)
    require(reproduced == baseline, [k for k in baseline if baseline[k] != reproduced.get(k)])
    return dict(trace=rows, raw_nlu=predictions, folds=folds, reproduced=reproduced), timings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("--risk", action="store_true")
    args = parser.parse_args()
    profile, guard = isolate()
    controls = guard.controls()
    pin = fingerprint()
    require(pin == "cb920c7ec2dd8495ab25aad9071a0ca6761d317c174f4dabb79b73e4c7705226", pin)
    model = load_model(args.archive)
    sys.path.insert(0, str(ROOT))
    from modules import nlu
    nlu._MODEL = model
    if args.risk:
        from tools.eval_nlu_risk_guard import main as risk
        status = risk()
        require(not guard.denied and not profile.exists(), guard.denied)
        return status
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        data, timings = evaluate(model)
    require(not guard.denied and not profile.exists(), guard.denied)
    data.update(guard_controls=controls, unexpected=guard.denied, profile_created=profile.exists(),
                runtime_sha256=pin, stdout=stdout.getvalue())
    print(json.dumps({"decisions": data, "timings_ns": timings}, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
