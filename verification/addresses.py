"""IP scope and network policy with all external transports replaced."""
from unittest.mock import patch

from skynet import services
from skynet.desk import DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding,parse
from skynet.native import Windows
from skynet.profile import check
from skynet.responses import spoken_reply


def trials(assets,uid):
    scopes = []
    for expected,phrases in [
        ("local",("ай пи","покажи мой айпи","назови внутренний ip-адрес","какой у меня локальный айпи?")),
        ("public",("скажи мой внешний ай пи","определи публичный ip адрес","какой у меня наружный ip?")),
        ("deny",("не показывай внешний ip","мой ip или внешний","мой внешний и локальный ip",
                 "он сказал покажи внешний ip","если нужен внешний ip","мой внешний ip на сайте",
                 "покажи внешний ip потом открой блокнот","расскажи о внешнем ip"))]:
        for text in phrases:
            intent = parse(text)
            check((intent.skill=="DENY" if expected=="deny" else
                   intent.skill=="SHOW_IP" and intent.value==expected),"scope")
            scopes.append([text,expected])
    sites = []
    state = ["ok"]
    body = b"8.8.8.8"
    class Response:
        length = None
        def __enter__(self):
            self.status = 302 if state[0]=="redirect" else 200
            return self
        def __exit__(self,*args):
            pass
        def getheader(self,key,default):
            return "text/html" if state[0]=="html" else "text/plain; charset=UTF-8"
        def read(self,n):
            check(n==65,"read limit")
            if state[0]=="short":
                self.length = 5
            return {"private":b"192.168.1.1","loopback":b"127.0.0.1","multicast":b"224.0.0.1",
                    "two":body+b" "+body,"long":bytes(65),"empty":b"","ipv6":b"::1",
                    "invalid":b"999.255.0.1"}.get(state[0],body)
    class Connection:
        def __init__(self,host,timeout):
            check(host=="api.ipify.org" and timeout==4,"fixed site")
        def request(self,method,path,headers):
            check((method,path)==("GET","/") and headers=={"Accept":"text/plain","Connection":"close"},
                  "request shape")
            sites.append(state[0])
            if state[0]=="timeout":
                raise TimeoutError()
        def getresponse(self):
            return Response()
        def close(self):
            pass
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    h = Host("desk-address-"+uid,True,platform=port)
    c = Console(h)
    text = "покажи внешний ip"
    rows = []
    try:
        with patch("http.client.HTTPSConnection",Connection):
            check(c.invoke("text",text)["code"]=="network_disabled","blocked")
            port.options["network"] = True
            for mode in ("cancel","permission","spoken","destination"):
                q = c.invoke("text",text)
                check(q["code"]=="windows" and "api.ipify.org" in q["preview"]["target"],"endpoint")
                if mode=="cancel":
                    c.invoke("cancel")
                elif mode=="permission":
                    port.options["network"] = False
                elif mode=="spoken":
                    check(c.invoke("text","да",q["nonce"])["status"]=="DENIED","spoken")
                with patch.object(services,"IP_SITE","invalid.example" if mode=="destination" else services.IP_SITE):
                    result = c.invoke("approve",q["nonce"])
                check(result["status"]=="DENIED" and not sites,"late scope")
                port.options["network"] = True
                rows.append([mode,result["status"],len(sites)])
            for mode in ("redirect","html","short","private","loopback","multicast","two","long",
                         "empty","ipv6","invalid","timeout","ok"):
                state[0] = mode
                q = c.invoke("text",text)
                total = len(sites)
                result = c.invoke("approve",q["nonce"])
                check(c.invoke("approve",q["nonce"])["status"]=="DENIED" and
                      len(sites)==total+1 and port.response is None,"single send")
                if mode!="ok":
                    check(result["status"]=="UNKNOWN" and not result["value"] and
                          c.invoke("text",text)["code"]=="disabled_or_unresolved","unknown")
                    c.invoke("reviewed",result["operation"])
                else:
                    check(result["status"]=="SUCCEEDED" and result["message"].endswith(body.decode()) and
                          body.decode() not in spoken_reply(result,result["message"]),"response")
                rows.append([mode,result["status"],len(sites)])
            with patch.object(services,"local_addresses",side_effect=[("a",),("b",)]):
                q = c.invoke("text","покажи локальный ip")
                r = c.invoke("approve",q["nonce"])
                check(r["status"]=="UNKNOWN" and not r["value"] and len(sites)==13,"interface changed")
            try:
                port.read("SHOW_IP")
            except ValueError:
                pass
            else:
                raise ValueError("unapproved route")
            check(body.decode() not in "\\n".join(h.profile.db.iterdump()),"address persisted")
            return dict(transport="synthetic",scopes=scopes,rows=rows,changed=r["status"],persisted=False)
    finally:
        h.close()
