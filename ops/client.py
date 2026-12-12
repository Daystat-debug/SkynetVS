"""Trusted local console. Never pass recognizer output to the control channel."""
import json
from pathlib import Path
import subprocess
import sys

from package import switch,sha,check


class Client:
    def __init__(self,exe,name,create=False):
        self.p = subprocess.Popen([str(exe),"--pipe","--profile",name,*(["--create"] if create else [])],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding="utf-8")
        self.start = json.loads(self.p.stdout.readline())
        check(self.start["status"]=="READY","startup")

    def __call__(self,*args):
        self.p.stdin.write(json.dumps(args)+"\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def close(self):
        if self.p.poll() is None:
            self.p.stdin.close()
            check(self.p.wait(timeout=10)==0,"shutdown")
        self.p.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self,*args):
        self.close()


def suggest(app,model,wav):
    window = app("listen")
    try:
        check(len(wav)<=400000,"length")
        reply = subprocess.run([sys.executable,"-I","-B","-X","utf8",str(Path(__file__).with_name("speech.py")),
                 str(model)],input=wav,capture_output=True,timeout=18,check=True)
        check(len(reply.stdout)<4096,"size")
        row = json.loads(reply.stdout)
        check(row["schema"]==1 and type(row["text"]) is str,"recognizer")
        return row,app("final",window["id"],row["text"])
    except BaseException:
        app("cancel")
        raise


def main():
    directory,slots,pin,name,*audio = sys.argv[1:]
    work = Path(directory)
    check(sha(work/"test.pub")==pin,"fingerprint")
    exe = switch(work,Path(slots),2,(work/"test.pub").read_bytes())
    if not audio:
        subprocess.run([str(exe),"--profile",name],check=True)
        return
    model,file = audio
    with Client(exe,name) as app:
        with Path(file).open("rb") as stream:
            row,r = suggest(app,model,stream.read(400001))
        print("Распознано",repr(row["text"]))
        if "review" in r and input("Принять как локальный текст? Введите ДА > ")=="ДА":
            result = app("review",r["review"])
            if result.get("code") in ("action","replace"):
                print(result["preview"])
                if input("Подтвердить действие? Введите ДА > ")=="ДА":
                    result = app("approve",result["nonce"])
            print(result.get("message",result["status"]))
        app("cancel")


if __name__=="__main__":
    main()
