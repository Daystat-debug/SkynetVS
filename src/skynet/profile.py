"""One local owner. Migrations never replace the operation or revocation journals."""
from contextlib import contextmanager, closing

import msvcrt
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys

LAB = Path("D:/SkynetVS-Lab")
INSTALLED_MODELS_ROOT: Path | None = None
SCHEMA = 2


def set_lab_root(path: Path, *, models_root: Path | None = None) -> None:
    """Switch the active profile container root (and optional installed Vosk models store)."""
    global LAB, INSTALLED_MODELS_ROOT
    resolved = Path(path).resolve(strict=True)
    check(not (resolved.lstat().st_file_attributes & 1024) and resolved.is_dir(), "lab_root")
    if models_root is not None:
        m_path = Path(models_root)
        check(m_path.is_absolute() and ".." not in m_path.parts, "models_root")
        for p in (*reversed(m_path.parents), m_path):
            if p.exists() or p.is_symlink() or p.is_junction():
                check(not (p.lstat().st_file_attributes & 1024), "models_root")
        INSTALLED_MODELS_ROOT = m_path
    else:
        INSTALLED_MODELS_ROOT = None
    LAB = resolved
    vp = sys.modules.get("skynet.vosk_pack")
    if vp is not None:
        vp.LAB = resolved


class ProfileBusyError(PermissionError):
    """Raised strictly when owner.lock is already held by another active owner."""


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def token():
    return secrets.token_hex(16)


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise


def connect(path, create=False):
    if create:
        path.touch(exist_ok=False)
    db = sqlite3.connect(path.resolve(strict=True).as_uri()+"?mode=rw", uri=True,
                         timeout=1, isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA secure_delete=ON")
    return db


def home(name):
    check(type(name) is str and re.fullmatch("[a-z0-9][a-z0-9_-]{0,47}",name),"lab_name")
    return LAB/("foundation-"+name)


class Profile:
    def __init__(self,name,create=False,*,desktop=False):
        self.desktop = desktop
        self.path = home(name)
        check(LAB.resolve(strict=True)==LAB,"lab_root")
        if create:
            self.path.mkdir()
        check(self.path.resolve(strict=True)==self.path and self.path.is_dir(),"path")
        for p in self.path.iterdir():
            check(not (p.lstat().st_file_attributes & 1024) and p.is_file()
                  and p.stat().st_nlink==1,"unexpected_link")
        self.lock = (self.path/"owner.lock").open("xb+" if create else "rb+")
        try:
            try:
                msvcrt.locking(self.lock.fileno(),msvcrt.LK_NBLCK,1)
            except PermissionError as exc:
                raise ProfileBusyError(exc.errno,"profile_busy","owner.lock") from exc
            if create:
                self.initialize()
            self.upgrade()
            self.db = connect(self.path/"control.db")
            self.scope = self.db.execute("SELECT scope FROM meta").fetchone()[0]
            check(self.scope==self.inspect()["scope"],"scope")
        except BaseException:
            self.close()
            raise

    def initialize(self):
        scope = token()
        with closing(connect(self.path/"control.db",True)) as db:
            db.executescript("""
            CREATE TABLE meta(scope TEXT PRIMARY KEY, revision INTEGER, watermark INTEGER);
            CREATE TABLE events(id TEXT PRIMARY KEY, hash TEXT, outcome TEXT);
            CREATE TABLE certainty(id TEXT PRIMARY KEY, skill TEXT, ticket TEXT, status TEXT);
            CREATE TABLE disabled(skill TEXT PRIMARY KEY);
            CREATE TABLE revoked(id TEXT PRIMARY KEY);
            CREATE TABLE facts(id TEXT PRIMARY KEY, kind TEXT, name TEXT, value TEXT,
                             context TEXT, source TEXT, since INTEGER, version INTEGER);
            """)
            db.execute("CREATE TABLE saved AS SELECT * FROM facts WHERE 0")
            db.execute("INSERT INTO meta VALUES(?,0,0)",(scope,))
        with closing(connect(self.path/"format.db",True)) as db:
            db.execute("CREATE TABLE format(scope TEXT PRIMARY KEY, version INTEGER, mark INTEGER)")
            db.execute("INSERT INTO format VALUES(?,?,0)",(scope,1))
        with closing(connect(self.path/"world.db",True)) as db:
            db.execute("CREATE TABLE world(scope TEXT PRIMARY KEY, revision INTEGER, op TEXT, state TEXT)")
            db.execute("INSERT INTO world VALUES(?,0,'','{}')",(scope,))
            db.execute("CREATE TABLE timer(scope TEXT PRIMARY KEY, generation INTEGER, timer_id TEXT,"
                       "deadline INTEGER, state TEXT, operation TEXT)")
            db.execute("INSERT INTO timer VALUES(?,0,'',0,'idle','')",(scope,))
            db.execute("CREATE TABLE delivered(id TEXT PRIMARY KEY)")
        from .kernel.journal import Journal
        Journal(self.path/"timer.db",scope,create=True).close()
        (self.path/"ready").write_bytes(b"SV-LAB-1")

    def inspect(self):
        with closing(connect(self.path/"format.db")) as db:
            return dict(db.execute("SELECT * FROM format").fetchone())

    def upgrade(self):
        check((self.path/"ready").read_bytes()==b"SV-LAB-1","incomplete")
        f = self.inspect()
        if self.desktop and f["version"]==3 and f.get("dialect")=="queue-1":
            return
        check(1<=f["version"]<=SCHEMA,"newer_schema")
        if f["version"]==SCHEMA:
            return
        check(f["version"]==1 and SCHEMA==2,"unsupported_upgrade")
        # A failed attempt can leave a private staging file. Never reuse its contents.
        stage = self.path/("stage-"+token()+".db")
        with closing(connect(self.path/"format.db")) as before, closing(connect(stage,True)) as after:
            before.backup(after)
            with transaction(after):
                after.execute("ALTER TABLE format ADD COLUMN dialect TEXT NOT NULL DEFAULT 'bounded-1'")
                with closing(connect(self.path/"control.db")) as ctrl:
                    mark = ctrl.execute("SELECT revision FROM meta").fetchone()[0]
                after.execute("UPDATE format SET version=2,mark=?",(mark,))
            check(after.execute("PRAGMA integrity_check").fetchone()[0]=="ok","migration")
        os.replace(stage,self.path/"format.db")

    def enable_queue(self):
        # Commit before the first multi-item write. An old binary must fail closed even after a crash.
        check(self.desktop,"queue_requires_desktop")
        with closing(connect(self.path/"format.db")) as db, transaction(db):
            row = db.execute("SELECT * FROM format").fetchone()
            check(row["scope"]==self.scope,"scope")
            if row["version"]==3:
                check(row["dialect"]=="queue-1","dialect")
                return
            check(row["version"]==2,"format")
            db.execute("UPDATE format SET version=3,dialect='queue-1',mark=?",(self.version,))

    def rollback_format(self):
        f = self.inspect()
        check(f["version"]==2 and f["mark"]==self.version,"writes_since_upgrade")
        with closing(connect(self.path/"format.db")) as db, transaction(db):
            db.execute("ALTER TABLE format DROP COLUMN dialect")
            db.execute("UPDATE format SET version=1")
        self.close()

    @property
    def version(self):
        return self.db.execute("SELECT revision FROM meta").fetchone()[0]

    def bump(self):
        self.db.execute("UPDATE meta SET revision=revision+1")

    def close(self):
        if getattr(self,"db",None) is not None:
            self.db.close()
        self.lock.close()
