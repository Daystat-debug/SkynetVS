"""Lexicon intervention in a disposable, sealed process. No labels or new operations."""
from dataclasses import replace
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import frames_transfer as engine
from frame_schemas import WEB


def probe(item):
    original = engine.read(item,None)
    if original["selected"] is None:
        return None
    ev = original["candidates"][original["selected"]]["evidence"]
    text = item["text"]
    _,a,b = ev["operation"]
    word = text[a:b].lower()
    alias = "ж"*(b-a)
    text = text[:a]+alias+text[b:]
    markers = ()
    if ev["object"]!=ev["operation"]:
        _,i,j = ev["object"]
        markers = ("щ"*(j-i),)
        text = text[:i]+markers[0]+text[j:]
    control = engine.read({"text":text},None)
    schema = engine.SCHEMAS[WEB]
    if alias in engine.VERBS:
        raise ValueError("occupied alias")
    try:
        engine.VERBS[alias] = engine.VERBS[word]
        implicit = (alias,) if word in schema.implicit_heads else ()
        engine.SCHEMAS[WEB] = replace(schema,implicit_heads=implicit,markers=markers)
        bound = engine.read({"text":text},None)
    finally:
        del engine.VERBS[alias]
        engine.SCHEMAS[WEB] = schema
    return dict(text=text,control=control,bound=bound)


if __name__=="__main__":
    sys.addaudithook(engine.v1.seal)
    turns = json.loads(sys.stdin.buffer.read())
    sys.stdout.buffer.write(json.dumps([probe(x) for x in turns],ensure_ascii=False).encode())
