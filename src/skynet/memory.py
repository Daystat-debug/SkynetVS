"""Owner-only persistence and independently checked replay of exact bindings."""

from .profile import transaction, token, check
from .knowledge import Lesson, infer


class Memory:
    def __init__(self,profile):
        self.p = profile

    def records(self):
        return [dict(row) for row in self.p.db.execute(
            "SELECT * FROM facts WHERE id NOT IN (SELECT id FROM revoked) ORDER BY version")]

    def activate(self,lesson,source,now):
        check(type(lesson) is Lesson and lesson.valid(),"lesson")
        uid = token()
        with transaction(self.p.db) as db:
            self.p.bump()
            db.execute("INSERT INTO facts VALUES(?,?,?,?,?,?,?,?)",
                       (uid,lesson.kind,lesson.name,lesson.value,lesson.context,source,now,self.p.version))
        return uid

    def resolve(self,kind,context,name):
        return infer(self.records(),kind,context,name)

    def verify(self,evidence,kind,context,name):
        if evidence.state!="unique" or not Lesson(kind,context,name,evidence.value).valid():
            return False
        rows = list(self.p.db.execute("SELECT id,value FROM facts WHERE kind=? AND context=? AND name=? "
                    "AND id NOT IN (SELECT id FROM revoked) ORDER BY id",(kind,context,name)))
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
