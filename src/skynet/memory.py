"""Owner-only persistence and independently checked replay of exact bindings."""

from .profile import transaction, token, check
from .examples import Examples
from .knowledge import Lesson, infer
from .kernel.coordinator import digest


class Memory:
    def __init__(self,profile):
        self.p = profile
        self.examples = Examples(profile)

    def records(self):
        return [dict(row) for row in self.p.db.execute(
            "SELECT * FROM facts WHERE id NOT IN (SELECT id FROM revoked) ORDER BY version")]

    def receipt(self,lesson,nonce,uid,now,version):
        binding = [self.p.scope,lesson.kind,lesson.context,lesson.name,lesson.value,nonce,uid,now,version]
        return nonce+"."+digest(binding)

    def activate(self,lesson,source,now,*,example=None):
        check(type(lesson) is Lesson and lesson.valid(),"lesson")
        uid = example.uid if example else token()
        with transaction(self.p.db) as db:
            if example:
                check(lesson==Lesson("phrase",example.context,example.text,"GREET")
                      and not db.execute("SELECT 1 FROM revoked WHERE id=?",(uid,)).fetchone(),"example_changed")
                self.examples.take(example)
            self.p.bump()
            if lesson.kind=="phrase":
                source = self.receipt(lesson,source,uid,now,self.p.version)
            db.execute("INSERT INTO facts VALUES(?,?,?,?,?,?,?,?)",
                       (uid,lesson.kind,lesson.name,lesson.value,lesson.context,source,now,self.p.version))
            if example:
                evidence = self.resolve("phrase",example.context,example.text)
                check(evidence.ids==(uid,) and self.verify(evidence,"phrase",example.context,example.text),
                      "example_activation")
        return uid

    def resolve(self,kind,context,name):
        return infer(self.records(),kind,context,name)

    def verify(self,evidence,kind,context,name):
        if evidence.state!="unique" or not Lesson(kind,context,name,evidence.value).valid():
            return False
        rows = list(self.p.db.execute("SELECT id,value,source,since,version FROM facts WHERE kind=? AND context=? AND name=? "
                    "AND id NOT IN (SELECT id FROM revoked) ORDER BY id",(kind,context,name)))
        if kind=="phrase":
            for row in rows:
                source = row["source"]
                if not isinstance(source,str) or len(source)!=97 or source!=self.receipt(
                        Lesson(kind,context,name,row["value"]),source[:32],row["id"],row["since"],row["version"]):
                    return False
        return (0<len(rows)<=32 and tuple(r[0] for r in rows)==evidence.ids
                and all(r[1]==evidence.value for r in rows))

    def remove(self,uid,erase=False):
        with transaction(self.p.db) as db:
            check(db.execute("SELECT id FROM facts WHERE id=?",(uid,)).fetchone(),"unknown_id")
            db.execute("INSERT OR IGNORE INTO revoked VALUES(?)",(uid,))
            if erase:
                db.execute("DELETE FROM facts WHERE id=?",(uid,))
                db.execute("DELETE FROM saved WHERE id=?",(uid,))
            self.p.bump()

    def checkpoint(self):
        with transaction(self.p.db) as db:
            db.execute("DELETE FROM saved")
            db.execute("INSERT INTO saved SELECT * FROM facts WHERE id NOT IN (SELECT id FROM revoked)")
            self.p.bump()

    def restore(self):
        # A snapshot can fill gaps only. Neither later edits nor tombstones roll back.
        with transaction(self.p.db) as db:
            db.execute("INSERT OR IGNORE INTO facts SELECT * FROM saved "
                       "WHERE id NOT IN (SELECT id FROM revoked)")
            self.p.bump()
