"""Private, inactive voice examples. A queued row has no route into infer()."""
from dataclasses import dataclass,asdict
from hashlib import sha256
import json
from pathlib import Path
import re

from .knowledge import CONTEXTS,phrase_allowed,action_name
from .kernel.coordinator import digest
from .profile import check,transaction

KEYS_SHA = "fc331e6c882743836e8b23122bd07088b61289e65f0f82349ff75e4720dc4954"


def novel(text):
    raw = Path(__file__).with_name("corpus_keys.json").read_bytes()
    check(sha256(raw).hexdigest()==KEYS_SHA,"example_index")
    return (phrase_allowed(text) and action_name(text)
            and sha256(text.encode()).hexdigest() not in json.loads(raw)["keys"])


@dataclass(frozen=True)
class Example:
    uid: str
    context: str
    text: str
    label: str = "GREET"
    origin: str = "voice"


class Examples:
    """Optional table in control.db. Older readers cannot use a row as a fact."""
    def __init__(self,profile):
        self.p = profile

    def seal(self,item,nonce,at,version):
        return digest(["example-1",self.p.scope,asdict(item),nonce,at,version])

    def rows(self,context):
        db = self.p.db
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='examples'").fetchone():
            return []
        rows = []
        for r in db.execute("SELECT * FROM examples WHERE context=? ORDER BY version DESC LIMIT 129",(context,)):
            item = Example(r["uid"],r["context"],r["text"],r["label"],r["origin"])
            check(item.context in CONTEXTS and item.origin=="voice" and item.label=="GREET"
                  and type(item.text) is str and phrase_allowed(item.text)
                  and type(item.uid) is str and re.fullmatch("[0-9a-f]{32}",item.uid)
                  and type(r["version"]) is int and 0<r["version"]<=self.p.version
                  and r["seal"]==self.seal(item,r["nonce"],r["at"],r["version"]),"example_receipt")
            rows.append(item)
        check(len(rows)<=128,"example_limit")
        return rows

    def review(self,item):
        check(type(item) is Example and item.context in CONTEXTS and item.label=="GREET"
              and item.origin=="voice" and re.fullmatch("[0-9a-f]{32}",item.uid)
              and novel(item.text),"example_invalid")
        rows = self.rows(item.context)
        check(len(rows)<128,"example_limit")
        check(all(row.text!=item.text for row in rows),"example_duplicate")

    def add(self,item,nonce,now):
        with transaction(self.p.db) as db:
            self.review(item)
            db.execute("CREATE TABLE IF NOT EXISTS examples (uid TEXT PRIMARY KEY, context TEXT, text TEXT, "
                       "label TEXT, origin TEXT, nonce TEXT UNIQUE, at INTEGER, version INTEGER, seal TEXT, "
                       "UNIQUE(context,text))")
            self.p.bump()
            seal = self.seal(item,nonce,now,self.p.version)
            db.execute("INSERT INTO examples VALUES(?,?,?,?,?,?,?,?,?)",
                       (item.uid,item.context,item.text,item.label,item.origin,nonce,now,self.p.version,seal))
            check(item in self.rows(item.context),"example_write")

    def take(self,item):
        """Remove exactly the reviewed candidate in the caller's transaction."""
        check(self.p.db.in_transaction and item in self.rows(item.context),"example_changed")
        check(self.p.db.execute("DELETE FROM examples WHERE uid=?",(item.uid,)).rowcount==1
              and item not in self.rows(item.context),"example_remove")

    def remove(self,item):
        with transaction(self.p.db):
            self.take(item)
            self.p.bump()
