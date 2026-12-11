"""Isolated decision worker. Only language modules are loaded before the I/O seal."""
import copy
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"core_54"),str(HERE.parent/"core_53"),str(HERE)]
from semantic_process import seal
from acquisition import Invalid, encode, fields, replay, require
from dialogue import read, reply, start, stop


def dispatch(msg):
    op = msg["op"]
    journal = msg["journal"]
    if op == "read":
        fields(msg,"op","journal","question","events","mode","reply")
        return read(msg["question"],msg["events"],journal,msg["mode"],msg["reply"])
    if op == "start":
        fields(msg,"op","journal","question","events","policy","episode","correction")
        state = start(msg["question"], msg["events"], msg["policy"], journal,
                      msg["episode"], msg["correction"])
    elif op == "reply":
        fields(msg,"op","journal","state","answer")
        state = msg["state"]
        answer = msg["answer"]
        require(state["request"] and answer.get("ticket") == state["request"]["ticket"], "stale_request")
        try:
            state, journal = reply(copy.deepcopy(state),journal,answer)
        except (ValueError,TypeError,KeyError,IndexError) as err:
            # A delivered invalid answer consumes its already-issued turn and ends the lesson.
            state["history"].append(dict(request=state["request"],invalid=str(err)))
            stop(state,"invalid_answer")
    elif op == "revoke":
        fields(msg,"op","journal","id")
        updated = journal+[dict(step="revoke",id=msg["id"])]
        replay(updated)
        return dict(journal=updated)
    else:
        raise Invalid("unknown_operation")
    return dict(state=state,journal=journal)


if __name__ == "__main__":
    sys.addaudithook(seal)
    try:
        result = dispatch(json.loads(sys.stdin.buffer.read()))
    except (ValueError, KeyError, TypeError, IndexError) as err:
        result = dict(error=str(err))
    sys.stdout.buffer.write(encode(result))
