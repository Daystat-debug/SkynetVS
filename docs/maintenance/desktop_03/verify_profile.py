"""Preserve an isolated, genuine 0.2 profile across a 0.3 GUI run."""
from contextlib import closing
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile

from verify_desktop import finish, window


def check(old, new, profile):
    def contents():
        with closing(sqlite3.connect((profile/"sync/outbox.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
            pending = db.execute("SELECT id,body FROM pending ORDER BY rowid").fetchall()
        return ((profile/"data/reminders.json").read_bytes(),
                (profile/"data/inbox_labeled.jsonl").read_bytes(), pending)
    # Reserve the loopback endpoint without listening; never send fixture events to an existing server.
    with socket.socket() as guard:
        guard.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        guard.bind(("127.0.0.1",38741))
        for mode in ("reminder","teach"):
            result = subprocess.run([old,"--profile",profile,"--probe",mode],cwd=old.parent,
                           capture_output=True,timeout=60,
                           env=dict(os.environ,SKYNETVS_DIAGNOSTIC_SYNC="1"))
            assert result.returncode == 0, (mode,result.stderr[-600:])
    before = contents()
    assert len(json.loads(before[0])["reminders"]) == 1
    assert any(json.loads(line).get("approved") for line in before[1].splitlines())
    assert before[2]
    p=subprocess.Popen([new,"--profile",profile],cwd=new.parent,env=dict(os.environ,SKYNETVS_DIAGNOSTIC_SYNC="0"))
    try:
        window(p).child_window(title="Готов к команде",control_type="Text").wait("visible",timeout=60)
    finally:
        finish(p)
    assert contents()==before
    return dict(reminders_file_byte_identical=True, approved_phrase_file_byte_identical=True,
                pending_ids_and_bodies_identical=len(before[2]), profile_origin="Desktop 0.2 synthetic")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        result=check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(tmp)/"profile")
    Path(sys.argv[3]).write_text(json.dumps(result, indent=2)+"\n", encoding="utf8")
