"""Finite external operations. Network and recording require separate local switches."""
from contextlib import closing
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time
from urllib.parse import quote_plus
import urllib.request

from .profile import check
from .win32 import wait_until

async def _media(skill,before):
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager
    manager = await GlobalSystemMediaTransportControlsSessionManager.request_async()
    session = manager.get_current_session()
    check(session is not None,"media_session_unavailable")
    props = await session.try_get_media_properties_async()
    status = session.get_playback_info().playback_status.name.title()
    result = dict(source=session.source_app_user_model_id,title=props.title,artist=props.artist,status=status,
                  position=int(session.get_timeline_properties().position.total_seconds()*10000000))
    if skill=="probe":
        return result
    check(all(result[key]==before[key] for key in ("source","title","artist","status")),"changed_session")
    action = {"MUSIC_NEXT":session.try_skip_next_async,"MUSIC_PREV":session.try_skip_previous_async,
              "MUSIC_PAUSE":session.try_pause_async,"MUSIC_PLAY":session.try_play_async,
              "MUSIC_RESTART":lambda:session.try_change_playback_position_async(0)}[skill]
    check(await action(),"media_refused")


def media(skill="probe",before=None):
    import asyncio
    async def run():
        return await asyncio.wait_for(_media(skill,before),4)
    return asyncio.run(run())


def media_ok(before,op):
    after = media()
    if before["source"]!=after["source"]:
        return False
    if op in ("MUSIC_NEXT","MUSIC_PREV"):
        return any(after[k]!=before[k] for k in ("title","artist"))
    if any(after[k]!=before[k] for k in ("title","artist")):
        return False
    if op=="MUSIC_RESTART":
        return before["position"]>30000000 and after["position"]<=30000000
    return after["status"]==("Playing" if op=="MUSIC_PLAY" else "Paused")


IP_SITE = "api.ipify.org"


def public_response():
    """Exactly one HTTPS GET to the fixed service. No redirect, cookies or retry."""
    from http.client import HTTPSConnection
    with closing(HTTPSConnection(IP_SITE,timeout=4)) as conn:
        conn.request("GET","/",headers={"Accept":"text/plain","Connection":"close"})
        with conn.getresponse() as reply:
            kind = reply.getheader("Content-Type","").partition(";")[0].strip().lower()
            check(reply.status==200 and kind=="text/plain","ip_http")
            data = reply.read(65)
            check(0<len(data)<=64 and reply.length in (None,0),"ip_length")
            return data


def public_address(data):
    from ipaddress import IPv4Address
    check(type(data) is bytes and 0<len(data)<=64,"ip_response")
    raw = data.decode("ascii").strip(" \t\r\n")
    ip = IPv4Address(raw)
    check(str(ip)==raw and ip.is_global and not ip.is_multicast and not ip.is_reserved,"ip_public")
    return str(ip)


def local_addresses():
    import psutil
    from socket import AF_INET
    from ipaddress import IPv4Address
    interfaces = psutil.net_if_stats()
    found = set()
    for name,addresses in psutil.net_if_addrs().items():
        if name not in interfaces or not interfaces[name].isup:
            continue
        for address in addresses:
            if address.family==AF_INET:
                ip = IPv4Address(address.address)
                if not (ip.is_loopback or ip.is_unspecified or ip.is_multicast or ip.is_reserved):
                    found.add(ip)
    return tuple(map(str,sorted(found)))


def weather(city):
    check(city and len(city)<65,"city")
    req = urllib.request.Request("https://wttr.in/"+quote_plus(city)+"?format=j1&lang=ru",
                                 headers={"User-Agent":"SkynetVS/1"})
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):
            return None
    with closing(urllib.request.build_opener(NoRedirect).open(req,timeout=4)) as result:
        check(result.url.startswith("https://wttr.in/"),"weather_site")
        current = json.loads(result.read(524288))["current_condition"][0]
        return f"{city} · {int(current['temp_C'])} °C, ощущается как {int(current['FeelsLikeC'])} °C"


class Recorder:
    def __init__(self,assets):
        self.assets = assets
        self.proc = self.path = self.started = None
        self.finalized = False
        self.expected = self.receipt = None

    def start(self,path,screen,mic,loop,quality,rate):
        check(self.proc is None and (screen or mic or loop) and not path.exists(),"recording")
        check(quality in (0,1) and rate in (96000,128000,192000),"format")
        check(shutil.disk_usage(path.parent).free>=128*1024**2,"recording_space")
        self.finalized = False
        self.path = path
        self.expected = (bool(screen),bool(mic or loop))
        self.receipt = None
        self.proc = p = subprocess.Popen([self.assets.get("recorder"),path,str(int(screen)),str(int(mic)),
                        str(int(loop)),str(quality),str(rate)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        response = queue.Queue(maxsize=1)
        reader = threading.Thread(target=lambda:response.put(p.stdout.readline(80)),daemon=True)
        reader.start()
        try:
            check(response.get(timeout=7).strip()==b"READY" and p.poll() is None,"not_ready")
            self.started = time.monotonic()
        except Exception:
            self.stop()
            raise

    def stop(self):
        p = self.proc
        if not p:
            return
        try:
            p.stdin.close()
            try:
                code = p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
                raise
            check(code==0,"finalization")
            self.finalized = self.started is not None
        finally:
            p.stdout.close()
            self.proc = self.started = None

    def complete(self):
        from .recording import identity,inspect_media,sha
        if not self.finalized or self.proc or not self.path or not self.expected:
            return False
        try:
            before = identity(self.path)
            if self.receipt and before!=self.receipt[0]:
                return False
            report = inspect_media(self.assets,self.path,*self.expected)
            checksum = sha(self.path)
            check(identity(self.path)==before and (not self.receipt or self.receipt[2]==checksum),"file replaced")
            self.receipt = before,report,checksum
            return True
        except (ValueError,OSError,subprocess.SubprocessError,KeyError,TypeError):
            return False
