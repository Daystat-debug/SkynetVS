"""Separate opt-in test. Exactly one GET. No address, headers or response body in the report."""
from hashlib import sha256
import http.client
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from skynet.assets import Assets
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import LAB,check,token
from skynet.responses import spoken_reply
from skynet.services import public_address


def trial(stand):
    sent = []
    observed = []
    request = http.client.HTTPSConnection.request
    receive = http.client.HTTPSConnection.getresponse
    class Counter:
        def request(self,method,url,body=None,headers=None,**kwargs):
            check(not sent and self.host=="api.ipify.org" and self.port==443 and method=="GET"
                  and url=="/" and body is None and not kwargs and
                  headers=={"Accept":"text/plain","Connection":"close"},"scope")
            sent.append(True)
            request(self,method,url,headers=headers)
        def getresponse(self):
            response = receive(self)
            observed.append(response.status)
            return response
    args = {"network":False}
    port = Windows(Assets(stand/"assets"),Understanding(),args)
    h = Host("desk-public-"+token()[:12],True,platform=port)
    c = Console(h)
    report = dict(site="api.ipify.org",scope="public",method="GET",verified=False)
    try:
        phrase = "мой внешний ip"
        check(c.invoke("text",phrase)["code"]=="network_disabled","default")
        args["network"] = True
        q = c.invoke("text",phrase)
        check(q.get("code")=="windows" and q["preview"]["skill"]=="SHOW_IP" and
              "api.ipify.org" in q["preview"]["target"] and h.pending[3][4].state=="public","plan")
        with patch.object(http.client.HTTPSConnection,"request",Counter.request),patch.object(
                http.client.HTTPSConnection,"getresponse",Counter.getresponse):
            r = c.invoke("approve",q["nonce"])
            args["network"] = False
            report.update(requests=len(sent),http=observed,outcome=r["status"],code=r["code"])
            check(not h.pending and len(sent)==1 and observed==[200] and r["status"]=="SUCCEEDED","outcome")
            value = r["value"]
            check(value==r["message"] and value.startswith("Внешний IPv4 · "),"reply")
            ip = public_address(value.split()[-1].encode("ascii"))
            check(port.response is None and ip not in spoken_reply(r,value) and
                  all(ip not in line for line in h.profile.db.iterdump()),"privacy")
            check([tuple(row) for row in h.profile.db.execute("SELECT skill,state FROM external")]==
                  [("SHOW_IP","SUCCEEDED")],"journal")
            report.update(verified=True,spoken_address=False,in_database=False)
    except Exception:
        # Never serialize diagnostics containing an address.
        report.update(requests=len(sent),http=observed)
    finally:
        h.close()
    return report


if __name__=="__main__":
    stand = Path(sys.argv[1]).resolve()
    check(LAB in stand.parents and sys.argv[2:]==["--one-approved-ip"],"approval")
    proof = stand/"one-public-address.json"
    files = ("language","host","native","services","interface","responses")
    hashes = {name:sha256((ROOT/"src/skynet"/(name+".py")).read_bytes()).hexdigest() for name in files}
    with proof.open("x",encoding="ascii") as f:
        report = trial(stand)
        report["sources"] = hashes
        json.dump(report,f,indent=2,sort_keys=True)
    print("verified" if report["verified"] else "not verified",report["requests"],report["http"])
