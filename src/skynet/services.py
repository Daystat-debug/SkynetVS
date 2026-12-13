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


def recording_key(path):
    # File size and mtime legitimately change between READY and finalization.
    info = path.stat()
    check(info.st_ino and info.st_nlink==1 and path.resolve(strict=True)==path,"recording_path")
    return info.st_dev,info.st_ino,info.st_birthtime_ns


def drain(process,*,signal=False):
    """The pinned helper stops on either input or EOF. Reap only our Popen."""
    try:
        try:
            if signal:
                check(process.poll() is None and not process.stdin.closed,"not_recording")
                check(process.stdin.write(b"\n")==1,"stop_pipe")
                process.stdin.flush()
        finally:
            try:
                process.stdin.close()
            finally:
                try:
                    code = process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise
        check(code==0,"finalization")
    finally:
        process.stdout.close()


def media_receipt(assets,path,expected):
    from .recording import identity,inspect_media,sha
    stamp = identity(path)
    report = inspect_media(assets,path,*expected)
    checksum = sha(path)
    check(identity(path)==stamp,"recording_changed")
    return stamp,report,checksum


class Finalization:
    """One recorder and one file. No worker access to Qt or the profile database."""
    def __init__(self,rec):
        self.rec,self.process,self.path,self.expected = rec,rec.proc,rec.path,rec.expected
        self.started,self.key = rec.started,rec.key
        self.control = self.process.stdin
        self.sent = False
        self.receipt = None
        self.gate = threading.Lock()
        self.closed = False
        self.handle = None
        self.done = threading.Event()

    def shutdown(self):
        # Exiting the application must close its own live producer even if a
        # command has been disabled. This is never an action acknowledgement.
        try:
            self.apply()
            self.verify()
        except Exception:
            pass
        finally:
            self.done.set()

    def binding(self):
        return [self.process.pid,self.path.name,self.expected,self.key]

    def same(self):
        r = self.rec
        return (r.proc is self.process and r.path==self.path and r.expected==self.expected
                and self.started is not None and r.started==self.started and r.key==self.key
                and self.process.stdin is self.control)

    def fresh(self):
        return self.same() and not self.sent and not self.control.closed and self.process.poll() is None

    def apply(self):
        check(self.fresh(),"not_recording")
        self.sent = True
        drain(self.process,signal=True)

    def verify(self):
        try:
            return self.inspect()
        except (OSError,ValueError,subprocess.SubprocessError,KeyError,TypeError):
            return False

    def inspect(self):
        import _winapi
        if not self.sent or self.process.poll()!=0 or not self.same() or not self.key:
            return False
        # Hold a read-only handle denying replacement and writes from before decode
        # until the owner commits or retires. Do not hash the file again on Qt.
        handle = _winapi.CreateFile(str(self.path),_winapi.GENERIC_READ,1,0,_winapi.OPEN_EXISTING,0,0)
        try:
            check(recording_key(self.path)==self.key,"recording_changed")
            receipt = media_receipt(self.rec.assets,self.path,self.expected)
            check(recording_key(self.path)==self.key,"recording_changed")
            with self.gate:
                if self.closed:
                    return False
                self.receipt = receipt
                self.handle,handle = handle,None
            return True
        finally:
            if handle is not None:
                _winapi.CloseHandle(handle)

    def release(self):
        import _winapi
        with self.gate:
            self.closed = True
            if self.handle is not None:
                _winapi.CloseHandle(self.handle)
                self.handle = None

    def settle(self,accepted):
        """Called only by the owner after execution. Never detach a replacement."""
        if not self.same() or not self.sent or self.process.poll() is None:
            return False
        rec = self.rec
        rec.proc = rec.started = None
        rec.finalized = bool(accepted and self.process.returncode==0 and self.handle is not None and self.receipt)
        rec.receipt = self.receipt if rec.finalized else None
        return rec.finalized


class Recorder:
    def __init__(self,assets):
        self.assets = assets
        self.proc = self.path = self.started = None
        self.finalized = False
        self.closing = None
        self.expected = self.receipt = self.key = self.sources = None

    def spawn(self,helper,path,screen,mic,loop,quality,rate):
        return subprocess.Popen([helper,path,str(int(screen)),str(int(mic)),str(int(loop)),str(quality),str(rate)],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)

    def start(self,path,screen,mic,loop,quality,rate,claim,cancelled):
        check(self.proc is None and (screen or mic or loop) and not path.exists(),"recording")
        check(quality in (0,1) and rate in (96000,128000,192000),"format")
        check(shutil.disk_usage(path.parent).free>=128*1024**2,"recording_space")
        helper = self.assets.get("recorder")
        self.path = path
        self.sources = screen,mic,loop
        self.expected = (bool(screen),bool(mic or loop))
        if not claim():
            return False
        self.proc = p = self.spawn(helper,path,screen,mic,loop,quality,rate)
        response = queue.Queue(maxsize=1)
        def read():
            try:
                line = p.stdout.readline(80)
            except (OSError,ValueError):
                line = b""
            response.put(line)
        threading.Thread(target=read,daemon=True).start()
        until = time.perf_counter()+7
        while not cancelled.is_set() and p.poll() is None and time.perf_counter()<until:
            try:
                line = response.get(timeout=.025)
            except queue.Empty:
                continue
            check(line.strip()==b"READY" and time.perf_counter()<until and not cancelled.is_set(),"not_ready")
            self.key = recording_key(path)
            self.started = time.monotonic()
            return True
        raise ValueError("not_ready")

    def live(self,path,sources):
        try:
            return (self.started is not None and self.proc is not None and self.path==path and
                    self.sources==tuple(sources[:3]) and not self.proc.stdin.closed and
                    self.key==recording_key(path) and self.proc.poll() is None)
        except (OSError,ValueError):
            return False

    def shutdown(self):
        if not self.closing:
            self.closing = Finalization(self)
            threading.Thread(target=self.closing.shutdown,daemon=True).start()
        return self.closing

    def stop(self):
        p = self.proc
        if not p:
            return
        try:
            drain(p)
        finally:
            self.finalized = False
            self.proc = self.started = None
