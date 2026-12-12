"""Durable A2 device. Observation uses a different, read-only connection."""
from contextlib import closing
import sqlite3

from .profile import connect, transaction, check
from .kernel.timer import Snapshot


class Reader:
    def __init__(self,profile):
        self.scope = profile.scope
        self.path = profile.path/"world.db"

    def query(self,statement,parameters):
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=ro",uri=True)) as db:
            row = db.execute(statement,parameters).fetchone()
            if row is None:
                raise OSError("no device")
            return row

    def read(self):
        return Snapshot(*self.query("SELECT generation,timer_id,deadline,state,operation "
                                     "FROM timer WHERE scope=?",(self.scope,)))


class TimerWriter:
    def __init__(self,profile,clock):
        self.reader = Reader(profile)
        self.clock = clock

    def apply(self,request):
        p = dict(request.parameters)
        with closing(connect(self.reader.path)) as db, transaction(db):
            now = self.clock()
            current = self.reader.read()
            check(request.scope_id==self.reader.scope and now<p["permit_until"] and
                  current.generation==p["generation"] and current.timer_id==p["prior_id"],"stale")
            cancel = request.action=="CANCEL_TIMER"
            check(current.active(now) if cancel else p["deadline"]>now,"expired")
            db.execute("UPDATE timer SET generation=generation+1,timer_id=?,deadline=?,state=?,"
                       "operation=? WHERE scope=?",(p["target"],p["deadline"],
                       "cancelled" if cancel else "active",request.request_id,self.reader.scope))
