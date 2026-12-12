"""One atomic pointer per lab. No profile writes, automatic downgrade or key discovery."""
from contextlib import contextmanager
import json
import msvcrt
import os
import re

from vault import LAB,freeze
from skynet.profile import check,token


def local(path):
    check(LAB in path.parents and ".." not in path.parts and path.resolve()==path
          and not path.is_symlink() and not path.is_junction(),"linked or external path")
    if path.is_file():
        check(path.stat().st_nlink==1,"shared file")
    return path


@contextmanager
def exclusive(stand):
    with local(stand/"deployment.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as exc:
            raise ValueError("deployment busy") from exc
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)


def valid(slot):
    return isinstance(slot,str) and re.fullmatch("slot-[a-f0-9]{12}",slot)


def state(stand):
    path = local(stand/"active")
    if not path.exists():
        return None,None
    check(path.stat().st_size<=256,"invalid active marker")
    raw = path.read_text("ascii")
    if valid(raw):  # build3–7
        return raw,None
    obj = json.loads(raw)
    check(isinstance(obj,dict) and set(obj)=={"active","previous"} and valid(obj["active"])
          and (obj["previous"] is None or valid(obj["previous"]) and obj["previous"]!=obj["active"]),
          "invalid active marker")
    return obj["active"],obj["previous"]


def switch(stand,before,target):
    # Caller holds exclusive() and has independently verified target.
    check(valid(target) and target!=before[0] and local(stand/target).is_dir(),"invalid target")
    pending = stand/("switch-"+token())
    with pending.open("xb") as f:
        f.write(freeze(dict(active=target,previous=before[0])))
        f.flush()
        os.fsync(f.fileno())
    check(state(stand)==before,"active changed")
    os.replace(pending,stand/"active")
    check(state(stand)==(target,before[0]),"switch unreadable")
    return stand/target
