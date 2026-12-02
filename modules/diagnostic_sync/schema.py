"""Closed v1 wire schema shared by the client and the local receiver."""
import json
import re

from modules.runtime_observation_trace import (
    EVENTS, EVENT_KIND, MAX_PHRASE_SEQUENCE, PHRASE_REASONS, REFUSAL_REASONS,
)

PORT = 38741
MAX_EVENT = 1024
BATCH = 16
MAX_BODY = 20 * 1024
QUEUE_LIMIT = 4096
FIELDS = {"kind", "event_id", "schema", "session_id", "phrase_sequence",
          "event", "reason", "control_state", "history_scope"}
HEX = re.compile("[0-9a-f]{32}")


def encode(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def decode(raw):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate_key")
        return result
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def canonical(event):
    if type(event) is not dict or set(event) != FIELDS:
        raise ValueError("fields")
    if type(event["schema"]) is not int or event["schema"] != 1 or event["kind"] != EVENT_KIND:
        raise ValueError("schema")
    for key in ("session_id", "event_id"):
        if type(event[key]) is not str or not HEX.fullmatch(event[key]):
            raise ValueError("identifier")
    seq = event["phrase_sequence"]
    if seq is not None and (type(seq) is not int or not 1 <= seq <= MAX_PHRASE_SEQUENCE):
        raise ValueError("sequence")
    name = event["event"]
    if type(name) is not str or name not in EVENTS:
        raise ValueError("event")
    reasons = {"NONE"}
    if name == "PHRASE_RETURNED":
        reasons = PHRASE_REASONS | {"OTHER"}
    elif name == "OBSERVATION_REFUSED":
        reasons = REFUSAL_REASONS
    states = ("ACTIVE", "PREPARING", "LEGACY", "UNKNOWN") if name.startswith("OBSERVATION_") else ("UNKNOWN",)
    if (type(event["reason"]) is not str or event["reason"] not in reasons
            or event["control_state"] not in states or event["history_scope"] not in ("PROJECT","OTHER","UNKNOWN")):
        raise ValueError("enum")
    body = encode(event)
    if len(body) > MAX_EVENT:
        raise ValueError("event_size")
    return body


def batch(body):
    if type(body) is not dict or set(body) != {"events"} or type(body["events"]) is not list:
        raise ValueError("batch")
    events = body["events"]
    if not 1 <= len(events) <= BATCH:
        raise ValueError("batch_size")
    rows = []
    for event in events:
        raw = canonical(event)
        rows.append((event["event_id"], raw))
    if len({k for k, _ in rows}) != len(rows):
        raise ValueError("duplicate_batch_id")
    return rows
