"""Isolated Windows application. Nothing is imported from a Desktop installation."""
import argparse
import json
from pathlib import Path
import sys

if not getattr(sys,"frozen",False):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from skynet.host import Host
from skynet.interface import Console
from skynet.profile import SCHEMA,home


def offline(event,args):
    if event in ("socket.connect","socket.bind","socket.getaddrinfo","socket.sendto",
                 "socket.__new__","os.system","subprocess.Popen","os.startfile"):
        raise PermissionError("offline")


def pipe(app):
    def send(r):
        print(json.dumps(r,ensure_ascii=False,allow_nan=False),flush=True)
    send(dict(status="READY",schema=SCHEMA,recovery=app.host.recovery))
    while line:=sys.stdin.readline(4097):
        if len(line)>4096 or not line.endswith("\n"):
            return
        try:
            row = json.loads(line)
            if type(row) is not list or not 1<=len(row)<=4 or any(type(x) is not str for x in row):
                raise ValueError("protocol")
            send(app.invoke(*row))
        except (ValueError,TypeError):
            send(dict(status="DENIED",code="invalid_control"))


def main():
    sys.addaudithook(offline)
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile",default="desk")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pipe",action="store_true")
    mode.add_argument("--rollback-format",action="store_true")
    mode.add_argument("--check-ui",action="store_true")
    parser.add_argument("--create",action="store_true")
    args = parser.parse_args()
    if args.rollback_format:
        from skynet.profile import Profile
        p = Profile(args.profile)
        try:
            p.rollback_format()
        finally:
            p.close()
        return
    host = Host(args.profile,args.create or not args.pipe and not home(args.profile).exists())
    try:
        app = Console(host)
        if args.pipe:
            sys.stdin.reconfigure(encoding="utf-8")
            sys.stdout.reconfigure(encoding="utf-8")
            pipe(app)
        else:
            if args.check_ui:
                import socket
                try:
                    socket.socket().close()
                except PermissionError as exc:
                    if str(exc)!="offline":
                        raise
                else:
                    raise RuntimeError("socket_available")
            from skynet.window import show
            show(app,smoke=args.check_ui)
    finally:
        host.close()


if __name__=="__main__":
    main()
