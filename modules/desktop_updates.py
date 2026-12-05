"""On-demand loopback retrieval. Only verified, unopened ZIP files leave staging."""
import base64
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import socket
import tempfile
import threading
import time

from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

from modules.desktop_delta import reconstruct
from modules.desktop_release import VERSION, KEYS, PORT, CHANNEL
from modules.desktop_installation import packages

LIMIT = 256 * 1024 * 1024
META_LIMIT = 8192
FIELDS = set("schema product channel status platform format version tree size sha256 issued expires".split())


class Refused(ValueError):
    pass


class Unavailable(Refused):
    pass


def strict_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise Refused("В описании повторяются поля.")
    return result


def numeric_version(value):
    if type(value) is not str or not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", value):
        raise Refused("Некорректная версия выпуска.")
    return tuple(map(int, value.split(".")))


@dataclass(frozen=True)
class Release:
    version: str
    digest: str
    size: int
    expires: int
    tree: str


def verify(raw, channel, *, installed=False):
    try:
        if len(raw) > META_LIMIT:
            raise ValueError()
        outer = json.loads(raw, object_pairs_hook=strict_object)
        if type(outer) is not dict or set(outer) != {"payload","signature"}:
            raise ValueError()
        payload = base64.b64decode(outer["payload"], validate=True)
        signature = bytes.fromhex(outer["signature"])
        VerifyKey(bytes.fromhex(KEYS[channel])).verify(payload, signature)
        obj = json.loads(payload, object_pairs_hook=strict_object)
        if type(obj) is not dict or set(obj) != FIELDS:
            raise ValueError()
    except (ValueError,TypeError,BadSignatureError,RecursionError) as error:
        raise Refused("Не удалось подтвердить подпись или формат описания.") from error
    if type(obj["schema"]) is not int or obj["schema"] != 1 or obj["product"] != "SkynetVS-Desktop" or obj["channel"] != channel:
        raise Refused("Описание относится к другому продукту или каналу.")
    if obj["status"] != "accepted":
        raise Refused("Выпуск не подтверждён владельцем канала.")
    if obj["platform"] != "windows-x64" or obj["format"] != "onedir-zip":
        raise Refused("Пакет несовместим с этой сборкой Windows x64.")
    if any(type(obj[k]) is not int for k in ("issued","expires","size")):
        raise Refused("Некорректные ограничения выпуска.")
    if not (obj["issued"] < obj["expires"] <= obj["issued"] + 31*86400) or (
            not installed and not obj["issued"] <= time.time() < obj["expires"]):
        raise Refused("Описание выпуска вне срока действия. Проверьте часы и каталог.")
    for key, width in (("sha256",64),("tree",40)):
        if type(obj[key]) is not str or not re.fullmatch("[0-9a-f]{"+str(width)+"}", obj[key]):
            raise Refused("Некорректный отпечаток выпуска.")
    if not 0 < obj["size"] <= LIMIT:
        raise Refused("Недопустимый размер пакета.")
    numeric_version(obj["version"])
    return Release(obj["version"],obj["sha256"],obj["size"],obj["expires"],obj["tree"])


def interrupt(sock):
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class Client:
    def __init__(self, channel, profile, install):
        if channel != CHANNEL:
            raise Refused("Канал отличается от канала сборки.")
        self.channel = channel
        self.profile = profile.resolve()
        self.install = install.resolve()
        self.stopped = threading.Event()
        self.sock = None
        self.full_retry = None

    def stop(self):
        self.stopped.set()
        interrupt(self.sock)

    @contextmanager
    def response(self, resource, timeout):
        conn = HTTPConnection("127.0.0.1", PORT, timeout=4)
        timer = None
        try:
            conn.connect()
            self.sock = conn.sock
            self.ensure_running()
            timer = threading.Timer(timeout, interrupt, args=(self.sock,))
            timer.daemon = True
            timer.start()
            conn.request("GET", f"/v1/{self.channel}/{resource}", headers={"Connection":"close"})
            with conn.getresponse() as reply:
                if reply.status == 404:
                    raise Unavailable("Ресурс обновления отсутствует.")
                if reply.status != 200:
                    raise Refused(f"Сервер обновлений вернул HTTP {reply.status}.")
                if reply.getheader("Transfer-Encoding") or reply.getheader("Content-Encoding"):
                    raise Refused("Неподдерживаемая передача пакета.")
                length = reply.getheader("Content-Length","")
                if not re.fullmatch("[0-9]{1,10}", length):
                    raise Refused("Сервер не подтвердил размер данных.")
                yield reply, int(length)
        except (OSError,HTTPException) as error:
            raise Refused("Локальный сервер обновлений недоступен или передача прервана.") from error
        finally:
            if timer:
                timer.cancel()
            conn.close()
            self.sock = None

    def ensure_running(self):
        if self.stopped.is_set():
            raise Refused("Получение обновления остановлено.")

    def signed_offer(self):
        with self.response("release.json", 10) as (reply, length):
            if not 0 < length <= META_LIMIT:
                raise Refused("Некорректный размер описания.")
            raw = reply.read(length)
            if len(raw) != length:
                raise Refused("Описание выпуска получено не полностью.")
        return raw, verify(raw, self.channel)

    def check(self):
        return self.signed_offer()[1]

    def installed_archive(self):
        from modules.desktop_slots import bounded, plain
        slot = self.install.parent
        if (self.install.name != "app" or not re.fullmatch("[0-9a-f]{20}", slot.name)
                or not re.fullmatch("[0-9a-f]{24}", slot.parent.name)
                or slot.parent.parent != packages()):
            return None
        try:
            path = plain(slot / "source.zip")
            if path.resolve(strict=True) != path:
                return None
            release = verify(bounded(slot / "release.json", META_LIMIT), self.channel, installed=True)
            if slot.name != release.digest[:20] or path.stat().st_size != release.size:
                return None
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                while block := stream.read(1024 * 1024):
                    self.ensure_running()
                    digest.update(block)
            if digest.hexdigest() == release.digest:
                return path, release.digest
        except (ValueError, OSError):
            self.ensure_running()
        return None

    def transfer(self, current, out, progress):
        base = self.installed_archive() if self.full_retry != current.digest else None
        if base:
            path, digest = base
            try:
                with self.response(f"{current.digest}-{digest}.delta", 90) as (reply, length):
                    if 0 < length < current.size:
                        with path.open("rb") as stream:
                            reconstruct(stream, reply, length, out, current, progress, self.ensure_running)
                        return
            except Unavailable:
                pass
            except (ValueError, OSError) as exc:
                self.ensure_running()
                self.full_retry = current.digest
                raise Refused("Изменения не получены или не прошли проверку. Повторите загрузку для получения полного пакета.") from exc

        with self.response(current.digest + ".zip", 90) as (reply, length):
            if length != current.size:
                raise Refused("Размер пакета отличается от подписанного.")
            digest = hashlib.sha256()
            left = length
            while left:
                self.ensure_running()
                block = reply.read(min(left, 256 * 1024))
                if not block:
                    raise Refused("Пакет получен не полностью.")
                left -= len(block)
                digest.update(block)
                out.write(block)
                if progress:
                    progress(length - left, length)
            if digest.hexdigest() != current.digest:
                raise Refused("SHA-256 пакета отличается от подписанного.")

    def download(self, offered, progress=None):
        current = self.check()
        if offered != current or numeric_version(current.version) <= numeric_version(VERSION):
            raise Refused("Предложение изменилось. Проверьте обновления снова.")
        folder = packages()/"downloads"
        resolved = folder.resolve()
        if (resolved != folder or any(resolved.is_relative_to(p) or p.is_relative_to(resolved)
                                      for p in (self.profile,self.install))):
            raise Refused("Недопустимое расположение каталога загрузок.")
        folder.mkdir(parents=True, exist_ok=True)
        target = folder/f"SkynetVS-{current.version}-{current.digest[:16]}.zip"
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=folder, prefix=".download-", suffix=".part", delete=False) as out:
                tmp = Path(out.name)
                self.transfer(current, out, progress)
                out.flush()
                os.fsync(out.fileno())
            if time.time() >= current.expires:
                raise Refused("Срок действия описания истёк во время загрузки.")
            self.ensure_running()
            os.replace(tmp,target)
            prune_downloads(folder, current)
            return target
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)

def prune_downloads(folder, current):
    """Prune only aged transport cache entries. Slots and model stores are independent."""
    if folder != packages() / "downloads" or folder.resolve() != folder:
        return
    try:
        for path in folder.iterdir():
            try:
                if path.resolve() != path or not path.is_file():
                    continue
                age = time.time() - path.stat().st_mtime
                if re.fullmatch(r"[.]download-[a-z0-9_]{8}[.]part", path.name) and age > 7 * 86400:
                    path.unlink()
                    continue
                match = re.fullmatch(r"SkynetVS-([0-9.]+)-[0-9a-f]{16}[.]zip", path.name)
                if match and age > 31 * 86400 and numeric_version(match[1]) < numeric_version(current.version):
                    path.unlink()
            except (OSError, ValueError):
                continue
    except OSError:
        pass
