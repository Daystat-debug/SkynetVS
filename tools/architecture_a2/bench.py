"""Isolated test composition, with a durable external timer and injected boundaries."""
from dataclasses import asdict, replace
import os
import sqlite3

from skynet_v2.coordinator import Turn
from skynet_v2.host import compose
from skynet_v2.journal import Journal
from virtual import Device, Witness, inspect

SCOPE = "1" * 32


class Rig:
    def __init__(self, path, *, create, emit=lambda log: None):
        self.path, self.emit = path, emit
        self.events = []
        self.device = Device(path / "timer.db", self.step)
        self.witness = Witness(path / "timer.db")
        self.last = self.question = None
        self.stop = self.during = None
        self.open(create)

    def open(self, create=False):
        self.log = Journal(self.path / "journal.db", SCOPE, create=create)
        self.input, self.app = compose(self.log, "local", self.device, self.witness,
                                       self.device.now, self.speak, step=self.step)

    def step(self, name):
        self.events.append(name)
        if name == self.stop:
            self.emit({"stop": name, "events": self.events})
            os._exit(73)
        if name == "armed":
            if self.during == "disable":
                self.app.set_enabled(False)
            if self.during == "change":
                self.device.replace_outside()
            if self.during == "delay":
                self.device.advance(5)
        if name == "returned" and self.during == "lost_read":
            self.witness.fail = True
        if name == "before_speech":
            if self.during == "off_after":
                self.app.set_enabled(False)
            if self.during == "expire_after":
                self.device.advance(301)
            if self.during == "change_after":
                self.device.replace_outside()

    def speak(self, text):
        self.events.append({"tts": text})
        if self.device.fault == "tts":
            raise OSError("no voice")

    def snapshot(self):
        return inspect(self.path)

    def execute(self, i, item, stop=None):
        self.events = []
        self.stop = stop
        self.during = item.get("during")
        fault = self.device.fault = item.get("fault", "")
        self.witness.fail = fault == "pre_read"
        if fault in ("write_intent", "write_receipt"):
            verb = "INSERT" if fault == "write_intent" else "UPDATE"
            self.log.db.execute(f"""CREATE TEMP TRIGGER fail_write BEFORE {verb} ON operations
                                    BEGIN SELECT RAISE(ABORT,'storage failure'); END""")
        cmd = item["cmd"]
        answer = None
        turn = None
        if cmd == "restart":
            self.log.close()
            self.open()
        elif cmd == "advance":
            self.device.advance(item["seconds"])
        elif cmd == "outside":
            self.device.replace_outside()
        elif cmd in ("on", "off"):
            self.app.set_enabled(cmd == "on")
        elif cmd == "reconcile":
            answer = self.app.reconcile()
        else:
            if cmd == "duplicate":
                turn = self.last
                if "change_text" in item:
                    turn = replace(turn, text=item["change_text"])
            else:
                turn = Turn(str(i), item.get("session", "local"), self.input.epoch() - int(item.get("old", False)),
                            self.device.now() + item.get("ttl", 30), item["text"],
                            "different" if item.get("wrong_question") else self.question if item.get("reply") else "",
                            item.get("channel", "local_text"), item.get("mode", "command"))
                self.last = turn
            payload = {"intent": "SET_TIMER", "slots": {"duration_seconds": 300}} if item.get("legacy") else turn
            if stop:
                self.emit({"interrupted_turn": asdict(turn)})
            answer = self.input.submit(payload)
            if answer["status"] == "ASK":
                self.question = answer["question"]
        row = dict(input=item, turn=asdict(turn) if turn else None, events=self.events,
                   reply=answer, snapshot=self.snapshot())
        self.emit(row)
        return row
