"""Bounded same-machine provider probe with no SkynetVS imports. Only protocol outcomes are retained."""
import asyncio
import json
from importlib.metadata import version
from pathlib import Path
import re
import sys
from unittest.mock import patch
import aiohttp
import edge_tts

async def probe(text,rate,volume):
    row = dict(text=text, rate=rate, volume=volume, frames=[], audio_bytes=0)
    receive = aiohttp.ClientWebSocketResponse.receive
    async def observe(ws,*args,**kwargs):
        msg = await receive(ws,*args,**kwargs)
        frame = {"type":msg.type.name}
        if msg.type == aiohttp.WSMsgType.TEXT:
            headers,_,body = msg.data.partition("\r\n\r\n")
            frame["path"] = next((h[5:].strip() for h in headers.splitlines() if h.startswith("Path:")),"")
            try:
                payload=json.loads(body)
                if isinstance(payload,dict):
                    frame["fields"]=sorted(payload.keys())
                    if isinstance(payload.get("audio"),dict):
                        frame["audio_fields"]=sorted(payload["audio"])
                        for key in ("type","codec","status","errorDetails"):
                            value=payload["audio"].get(key)
                            if isinstance(value,str) and re.fullmatch(r"[a-zA-Z _0-9.,:-]{1,160}",value):
                                frame["audio_"+key]=value
                    # Keep provider error/status names only, never IDs or headers.
                    for k in ("status","errorCode","reason"):
                        v=payload.get(k)
                        if isinstance(v,str) and re.fullmatch(r"[a-zA-Z _0-9.-]{1,120}",v):frame[k]=v
            except ValueError: pass
        elif msg.type == aiohttp.WSMsgType.CLOSE:
            frame["code"]=msg.data
            if isinstance(msg.extra,str) and re.fullmatch(r"[\w .,:/;'-]{0,180}",msg.extra):frame["reason"]=msg.extra
        if ws.close_code is not None: frame["close_code"]=int(ws.close_code)
        row["handshake_status"]=ws._response.status
        row["frames"].append(frame)
        return msg
    with patch.object(aiohttp.ClientWebSocketResponse,"receive",observe):
        try:
            async with asyncio.timeout(18):
                async for data in edge_tts.Communicate(text,"ru-RU-SvetlanaNeural",rate=rate,volume=volume,
                                                       connect_timeout=5,receive_timeout=8).stream():
                    if data["type"]=="audio":row["audio_bytes"]+=len(data["data"])
        except Exception as e:row["error"]=type(e).__name__
    return row

async def main():
    report={"edge_tts":version("edge-tts"),"aiohttp":version("aiohttp"),"voice":"ru-RU-SvetlanaNeural","runs":[]}
    for text,rate,volume in [("Привет.","-10%","-36%"),("Запись звука началась.","-10%","-36%"),("Привет.","-10%","+0%"),("Привет.","+0%","-36%"),("Привет.","+0%","+0%")]:
        report["runs"].append(await probe(text,rate,volume))
    Path(sys.argv[1]).write_text(json.dumps(report,indent=2,ensure_ascii=False),"utf8")

if __name__=="__main__":asyncio.run(main())
