"""Fetch the candidate from a disposable instance of the currently deployed image."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
from uuid import uuid4

def docker(*args):
    return subprocess.check_output(["docker",*args],text=True).strip()

if __name__=="__main__":
    catalog,output=map(Path,sys.argv[1:])
    receipt=json.loads((Path(__file__).parent/"delivery.json").read_bytes())
    image=docker("inspect","--format","{{.Image}}","skynetvs-updates-1")
    label="sky-voice-qa-"+uuid4().hex[:12]
    docker("network","create",label)
    cid=None
    try:
        cid=docker("run","--rm","-d","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges",
             "--network",label,"-p","127.0.0.1::8080","--mount",
             f"type=bind,source={catalog.resolve()},target=/catalog,readonly",image)
        address=docker("port",cid,"8080/tcp")
        if not address.startswith("127.0.0.1:"):
            raise ValueError(address)
        endpoint="http://"+address+"/v1/lab/"
        for attempt in range(20):
            try:
                with urllib.request.urlopen(endpoint+"release.json",timeout=3) as response:
                    envelope=response.read()
                break
            except OSError:
                if attempt==19:raise
                time.sleep(.25)
        assert envelope==(catalog/"lab/release.json").read_bytes()
        with urllib.request.urlopen(endpoint+receipt["sha256"]+".zip",timeout=30) as response:
            count=int(response.headers["Content-Length"])
            digest=hashlib.file_digest(response,"sha256").hexdigest()
        assert count==receipt["bytes"] and digest==receipt["sha256"]
    finally:
        if cid:docker("stop","-t","2",cid)
        docker("network","rm",label)
    output.write_text(json.dumps(dict(image=image,bytes=count,served_sha256=digest,
                           manifest_bytes_match=True,isolated_lab_authority=True),indent=2)+"\n","utf8")
