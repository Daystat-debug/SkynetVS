"""On-demand loopback and signed HTTPS updates, Ed25519 manifest verification, delta reconstruction, and side-by-side slots."""
from __future__ import annotations

import base64
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import inspect
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import stat
import struct
import tempfile
import threading
import time
from urllib.parse import unquote, urlsplit
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from .lab_release import CHANNEL, KEYS, PORT, VERSION

LIMIT = 268_435_456
META_LIMIT = 8192
FIELDS = frozenset("schema product channel status platform format version tree size sha256 issued expires".split())

MAGIC = b"SKYZIP1\0"
RECORD = struct.Struct("<BII")
BLOCK = 256 * 1024
MAX_RECORDS = 8194


class Refused(ValueError):
    """Rejected manifest, archive, slot state, or transport violation."""


class Unavailable(Refused, OSError):
    """Requested optional or missing update resource (HTTP 404)."""


def strict_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise Refused("В описании повторяются поля.")
    return result


def numeric_version(text: str) -> tuple[int, int, int]:
    if type(text) is not str or not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", text):
        raise Refused("Некорректная версия выпуска.")
    a, b, c = map(int, text.split("."))
    return (a, b, c)


@dataclass(frozen=True)
class Release:
    version: str
    digest: str
    size: int
    expires: int
    tree: str
    issued: int = 0
    channel: str = CHANNEL


def verify(
    raw: bytes,
    channel: str = CHANNEL,
    *,
    installed: bool = False,
    public_key: str | None = None,
) -> Release:
    from nacl.exceptions import BadSignatureError
    from nacl.signing import VerifyKey

    key_hex = KEYS.get(channel) if public_key is None else public_key
    if type(key_hex) is not str or not re.fullmatch(r"[0-9a-f]{64}", key_hex):
        raise Refused("Неизвестный ключ канала обновлений.")
    try:
        if not isinstance(raw, (bytes, bytearray)) or len(raw) > META_LIMIT:
            raise ValueError()
        outer = json.loads(raw, object_pairs_hook=strict_object)
        if type(outer) is not dict or set(outer) != {"payload", "signature"}:
            raise ValueError()
        if type(outer["payload"]) is not str or type(outer["signature"]) is not str:
            raise ValueError()
        if not re.fullmatch(r"[0-9a-f]{128}", outer["signature"]):
            raise ValueError()
        payload = base64.b64decode(outer["payload"], validate=True)
        signature = bytes.fromhex(outer["signature"])
        VerifyKey(bytes.fromhex(key_hex)).verify(payload, signature)
        obj = json.loads(payload, object_pairs_hook=strict_object)
        if type(obj) is not dict or set(obj) != FIELDS:
            raise ValueError()
    except (ValueError, TypeError, KeyError, BadSignatureError, RecursionError, UnicodeDecodeError) as error:
        raise Refused("Не удалось подтвердить подпись или формат описания.") from error

    if (
        type(obj["schema"]) is not int
        or obj["schema"] != 1
        or obj["product"] != "SkynetVS-Desktop"
        or obj["channel"] != channel
    ):
        raise Refused("Описание относится к другому продукту или каналу.")
    if obj["status"] != "accepted":
        raise Refused("Выпуск не подтверждён владельцем канала.")
    if obj["platform"] != "windows-x64" or obj["format"] != "onedir-zip":
        raise Refused("Пакет несовместим с этой сборкой Windows x64.")
    if any(type(obj[k]) is not int for k in ("issued", "expires", "size")):
        raise Refused("Некорректные ограничения выпуска.")
    if not (obj["issued"] < obj["expires"] <= obj["issued"] + 31 * 86400) or (
        not installed and not (obj["issued"] <= time.time() < obj["expires"])
    ):
        raise Refused("Описание выпуска вне срока действия. Проверьте часы и каталог.")
    for key, width in (("sha256", 64), ("tree", 40)):
        if type(obj[key]) is not str or not re.fullmatch(f"[0-9a-f]{{{width}}}", obj[key]):
            raise Refused("Некорректный отпечаток выпуска.")
    if not (0 < obj["size"] <= LIMIT):
        raise Refused("Недопустимый размер пакета.")
    numeric_version(obj["version"])
    return Release(
        version=obj["version"],
        digest=obj["sha256"],
        size=obj["size"],
        expires=obj["expires"],
        tree=obj["tree"],
        issued=obj["issued"],
        channel=obj["channel"],
    )


def checked(path: Path) -> Path:
    if path.exists() or path.is_symlink() or path.is_junction():
        if path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise Refused("Недопустимая ссылка в каталоге пакетов.")
    return path


def plain(path: Path) -> Path:
    if path.is_symlink() or path.is_junction() or (
        path.exists() and (path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    ):
        raise Refused("Недопустимая ссылка в каталоге установки.")
    return path


def bounded(path: Path, limit: int) -> bytes:
    with plain(path).open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise Refused("Некорректный размер служебного файла.")
    return data


def write_json(path: Path, obj) -> None:
    tmp = path.with_name("." + uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf8") as f:
            json.dump(obj, f, ensure_ascii=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path: Path):
    return json.loads(bounded(path, 8192), object_pairs_hook=strict_object)


_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?$")
_UPDATE_ENDPOINT_FILE = "update_endpoint.json"


def normalize_update_endpoint(
    raw: str | None,
    *,
    channel: str = CHANNEL,
    default_port: int = PORT,
) -> str | None:
    """Validate and canonicalize an update server URL.

    Returns None for the default local loopback server (127.0.0.1:<default_port>),
    canonical ``http://127.0.0.1:<port>`` for a non-default loopback port, or
    canonical ``https://<host>[:<port>][/<base_path>]`` for remote HTTPS / devtunnel servers.
    """
    if channel not in KEYS:
        raise Refused("Недопустимый канал обновлений.")
    if type(default_port) is not int or not (1 <= default_port <= 65535):
        raise Refused("Недопустимый порт локального сервера обновлений.")
    if raw is None:
        return None
    if type(raw) is not str:
        raise Refused("Некорректный адрес источника обновлений.")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw):
        raise Refused("Адрес источника обновлений содержит недопустимые управляющие символы.")
    text = raw.strip()
    if not text or text.lower() in ("default", "local"):
        return None
    if any(ch.isspace() for ch in text):
        raise Refused("Адрес источника обновлений не должен содержать пробелы.")
    if "\\" in text or "?" in text or "#" in text:
        raise Refused("Адрес источника обновлений не должен содержать параметры запроса, фрагмент или обратный слэш.")

    try:
        parsed = urlsplit(text)
    except ValueError as error:
        raise Refused("Некорректный формат адреса источника обновлений.") from error

    scheme = parsed.scheme.lower()
    if scheme not in ("https", "http"):
        raise Refused("Разрешён только защищённый протокол https:// (или локальный http://127.0.0.1).")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise Refused("Адрес источника обновлений не должен содержать учётные данные.")
    if parsed.query or parsed.fragment:
        raise Refused("Адрес источника обновлений не должен содержать параметры запроса или фрагмент.")

    netloc = parsed.netloc
    if not netloc or "[" in netloc or "]" in netloc:
        raise Refused("Некорректный хост источника обновлений.")
    if ":" in netloc:
        raw_host, raw_port = netloc.rsplit(":", 1)
        if not re.fullmatch(r"[0-9]{1,5}", raw_port):
            raise Refused("Некорректный порт источника обновлений.")
        port_num: int | None = int(raw_port)
        if not (1 <= port_num <= 65535):
            raise Refused("Порт источника обновлений должен быть в диапазоне 1..65535.")
    else:
        raw_host = netloc
        port_num = None

    host = raw_host.lower()
    if not host or ".." in host or not _HOST_RE.fullmatch(host) or any(
        not label or label.startswith("-") or label.endswith("-") for label in host.split(".")
    ):
        raise Refused("Некорректный хост источника обновлений.")

    path = parsed.path or ""
    decoded_path = unquote(path)
    if (
        ".." in path
        or ".." in decoded_path
        or "//" in path
        or "\\" in decoded_path
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch.isspace() for ch in decoded_path)
    ):
        raise Refused("Адрес источника обновлений содержит недопустимый путь.")

    clean_path = path.rstrip("/")
    if clean_path.endswith("/release.json"):
        clean_path = clean_path[: -len("/release.json")]
    chan_suffix = f"/v1/{channel}"
    if clean_path.endswith(chan_suffix):
        clean_path = clean_path[: -len(chan_suffix)]
    clean_path = clean_path.rstrip("/")

    if scheme == "http":
        if host != "127.0.0.1":
            raise Refused("Открытый протокол http:// разрешён только для локального адреса 127.0.0.1.")
        if clean_path:
            raise Refused("Для локального адреса http://127.0.0.1 не допускается произвольный путь.")
        eff_port = default_port if port_num is None else port_num
        if eff_port == default_port:
            return None
        return f"http://127.0.0.1:{eff_port}"

    port_suffix = "" if port_num in (None, 443) else f":{port_num}"
    return f"https://{host}{port_suffix}{clean_path}"


def update_endpoint_path(profile: Path | None) -> Path | None:
    """Return the R42-compliant path for update_endpoint.json (never inside foundation-*)."""
    if profile is None:
        return None
    p = Path(profile)
    if p.name.startswith("foundation-"):
        return p.parent / ("runtime-" + p.name) / _UPDATE_ENDPOINT_FILE
    return p / "desktop-b" / _UPDATE_ENDPOINT_FILE


def load_saved_update_endpoint(
    profile: Path | None,
    *,
    channel: str = CHANNEL,
    default_port: int = PORT,
) -> str | None:
    """Read saved update_endpoint.json without ever creating directories or files."""
    path = update_endpoint_path(profile)
    if path is None:
        return None
    p = Path(profile) if profile is not None else None
    if p is not None:
        plain(p)
    plain(path.parent)
    plain(path)
    if not path.exists():
        return None
    if not path.is_file():
        raise Refused("Некорректный файл настройки источника обновлений.")
    obj = read_json(path)
    if type(obj) is not dict or set(obj) != {"endpoint"}:
        raise Refused("Некорректный формат настройки источника обновлений.")
    return normalize_update_endpoint(obj["endpoint"], channel=channel, default_port=default_port)


def save_update_endpoint(
    profile: Path,
    raw: str | None,
    *,
    channel: str = CHANNEL,
    default_port: int = PORT,
) -> str | None:
    """Validate and atomically persist (or remove on default) update_endpoint.json with R42 isolation."""
    normalized = normalize_update_endpoint(raw, channel=channel, default_port=default_port)
    path = update_endpoint_path(profile)
    if path is None:
        raise Refused("Не задан профиль для сохранения источника обновлений.")
    p = Path(profile)
    for part in (*reversed(p.parents), p):
        plain(part)
    plain(path.parent)
    plain(path)
    if normalized is None:
        if path.exists():
            path.unlink()
        return None
    if path.parent.name.startswith("foundation-"):
        raise Refused("Запрещено сохранять настройки источника обновлений внутри каталога foundation-*.")
    path.parent.mkdir(parents=True, exist_ok=True)
    plain(path.parent)
    write_json(path, {"endpoint": normalized})
    return normalized


def format_update_endpoint_label(endpoint: str | None, *, default_port: int = PORT) -> str:
    """Return a concise UI label for the active update source."""
    if not endpoint:
        return f"127.0.0.1:{default_port}"
    parsed = urlsplit(endpoint)
    if parsed.scheme.lower() == "https":
        host_disp = parsed.netloc or (parsed.hostname or "")
        return f"HTTPS ({host_disp})"
    port = parsed.port or default_port
    return f"127.0.0.1:{port}"


def slot_id(value) -> str:
    if value != "base" and (type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}", value)):
        raise Refused("Некорректная запись выбора версии.")
    return value


def packages(*, create: bool = True, channel: str = CHANNEL) -> Path | None:
    if channel not in KEYS:
        raise Refused("Недопустимый канал пакетов.")
    local_appdata = os.environ.get("LOCALAPPDATA")
    if not local_appdata:
        raise Refused("Не задан каталог LOCALAPPDATA.")
    root = Path(local_appdata) / "SkynetVS-Packages" / channel
    for part in (*reversed(root.parents), root):
        checked(part)
    marker = root / ".skynetvs-package-store"
    identity = "SkynetVS Desktop packages v2 " + channel
    if not root.exists():
        if not create:
            return None
        root.mkdir(parents=True, exist_ok=True)
    if not checked(marker).exists() and create and not any(root.iterdir()):
        try:
            with marker.open("x", encoding="ascii") as f:
                f.write(identity)
        except FileExistsError:
            pass
    if not checked(marker).is_file() or marker.read_text("ascii") != identity:
        raise Refused("Каталог пакетов не принадлежит этой установке.")
    return root


def members(z: ZipFile) -> dict[str, object]:
    infos = z.infolist()
    if not (2 <= len(infos) <= 4096) or sum(i.file_size for i in infos) > 1024**3:
        raise Refused("Архив превышает бюджет распаковки.")
    result = {}
    roots = set()
    used = set()
    for i in infos:
        parts = i.orig_filename.split("/")
        if len(parts) < 2 or len(parts) > 24 or len(i.orig_filename) > 230:
            raise Refused("Некорректный путь в пакете.")
        for part in parts:
            if (
                not re.fullmatch(r"[A-Za-z0-9_+(). -]+", part)
                or part.endswith((".", " "))
                or re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", part)
            ):
                raise Refused("Недопустимое имя файла в пакете.")
        roots.add(parts[0])
        rel = "/".join(parts[1:])
        if (
            len(roots) != 1
            or rel.lower() in used
            or (rel != "SkynetVS.exe" and not rel.startswith("_internal/"))
            or (i.flag_bits & 1)
            or i.compress_type not in (ZIP_DEFLATED, ZIP_STORED)
            or (i.external_attr >> 28) not in (0, 8)
            or (i.external_attr & 0x410)
            or i.file_size > LIMIT
        ):
            raise Refused("Неподдерживаемое содержимое архива.")
        used.add(rel.lower())
        result[rel] = i
    if not {"SkynetVS.exe", "_internal/desktop-build.json"} <= result.keys():
        raise Refused("Комплект программы неполон.")
    return result


def inspect_archive(archive: Path, app: Path, release: Release, *, extract: bool) -> None:
    archive = Path(archive)
    app = Path(app)
    with plain(archive).open("rb") as raw:
        if os.fstat(raw.fileno()).st_size != release.size or hashlib.file_digest(raw, "sha256").hexdigest() != release.digest:
            raise Refused("SHA-256 или размер ZIP отличается от подписанного.")
        raw.seek(0)
        with ZipFile(raw) as z:
            files = members(z)
            if any(len(str(app / rel)) >= 259 for rel in files):
                raise Refused("Слишком длинный путь установки. Нужен более короткий локальный каталог.")
            info = files["_internal/desktop-build.json"]
            if info.file_size > 65536:
                raise Refused("Некорректная квитанция сборки.")
            receipt = json.loads(z.read(info), object_pairs_hook=strict_object)
            if (
                type(receipt) is not dict
                or receipt.get("tree") != release.tree
                or receipt.get("version") != "Desktop Preview " + release.version
                or type(receipt.get("profile_schema")) is not int
                or receipt["profile_schema"] != 1
                or receipt.get("channel") != release.channel
                or type(receipt.get("install_protocol")) is not int
                or receipt["install_protocol"] != 2
            ):
                raise Refused("Пакет несовместим с форматом установки или профиля.")
            if not extract:
                actual = set()
                for path in plain(app).rglob("*"):
                    plain(path)
                    if path.is_file():
                        actual.add(path.relative_to(app).as_posix())
                if actual != files.keys():
                    raise Refused("Состав установленной версии изменился.")
            for rel, item in files.items():
                dest = app / rel
                with z.open(item) as source:
                    if extract:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with dest.open("xb") as target:
                            shutil.copyfileobj(source, target, 256 * 1024)
                    else:
                        with plain(dest).open("rb") as target:
                            if hashlib.file_digest(source, "sha256").digest() != hashlib.file_digest(target, "sha256").digest():
                                raise Refused("Файлы установленной версии изменились.")


class Slots:
    def __init__(
        self,
        base_exe: Path,
        profile: Path,
        channel: str = CHANNEL,
        *,
        public_key: str | None = None,
    ):
        self.base = Path(base_exe).resolve()
        self.channel = channel
        self.profile = Path(profile).resolve()
        self.public_key = public_key
        if channel not in KEYS:
            raise Refused("Недопустимый канал установки.")
        identity = "\n".join((os.path.normcase(str(self.base)), channel, os.path.normcase(str(self.profile))))
        key = hashlib.sha256(identity.encode("utf8")).hexdigest()[:24]
        store = packages(create=True, channel=channel)
        assert store is not None
        self.root = store / key
        if any(self.root.is_relative_to(p) or p.is_relative_to(self.root) for p in (self.base.parent, self.profile)):
            raise Refused("Каталог версий пересекается с приложением или профилем.")
        for parent in (*reversed(self.root.parents), self.root):
            plain(parent)
        self.root.mkdir(parents=True, exist_ok=True)

    def state(self) -> dict[str, str | None]:
        path = self.root / "active.json"
        if not path.exists():
            return {"active": "base", "previous": None}
        data = read_json(path)
        if type(data) is not dict or set(data) != {"active", "previous"}:
            raise Refused("Некорректная запись выбора версии.")
        return {
            "active": slot_id(data["active"]),
            "previous": slot_id(data["previous"]) if data["previous"] is not None else None,
        }

    def commit(self, active: str, previous: str | None) -> None:
        write_json(
            self.root / "active.json",
            {
                "active": slot_id(active),
                "previous": slot_id(previous) if previous is not None else None,
            },
        )

    def resolve(self, tag: str) -> tuple[Path, str]:
        if slot_id(tag) == "base":
            return self.base, VERSION
        folder = plain(self.root / tag[:20])
        rel = verify(
            bounded(folder / "release.json", META_LIMIT),
            self.channel,
            installed=True,
            public_key=self.public_key,
        )
        if numeric_version(rel.version) <= numeric_version(VERSION):
            raise Refused("Базовый установщик уже содержит более новую или ту же версию.")
        if rel.digest != tag:
            raise Refused("Неверная идентичность слота.")
        inspect_archive(folder / "source.zip", folder / "app", rel, extract=False)
        return folder / "app/SkynetVS.exe", rel.version

    def prepare(self, client: Client, digest: str, version: str = VERSION) -> Release:
        raw, release = client.signed_offer()
        if release.digest != slot_id(digest) or numeric_version(release.version) <= numeric_version(version):
            raise Refused("Предложение изменилось или версия не новее установленной.")
        store = packages(create=True, channel=self.channel)
        assert store is not None
        cache = store / "downloads"
        path = cache / f"SkynetVS-{release.version}-{digest[:16]}.zip"
        if path.resolve() != path:
            raise Refused("Недопустимый путь к загруженному пакету.")
        stage = Path(tempfile.mkdtemp(prefix=".prepare-" + uuid4().hex[:8] + "-", dir=self.root))
        try:
            with plain(path).open("rb") as src, (stage / "source.zip").open("xb") as dst:
                if os.fstat(src.fileno()).st_size != release.size:
                    raise Refused("Размер ZIP отличается от подписанного.")
                left = release.size
                while left:
                    block = src.read(min(left, 256 * 1024))
                    if not block:
                        raise Refused("Неполный ZIP.")
                    dst.write(block)
                    left -= len(block)
            (stage / "release.json").write_bytes(raw)
            inspect_archive(stage / "source.zip", stage / "app", release, extract=True)
            final = self.root / digest[:20]
            if final.exists():
                self.resolve(digest)
            else:
                stage.rename(final)
            return release
        finally:
            if stage.exists():
                shutil.rmtree(stage)


def _notify_progress(callback, done: int, total: int) -> None:
    if callback is None:
        return
    try:
        sig = inspect.signature(callback)
    except (TypeError, ValueError):
        try:
            callback(done, total)
        except TypeError:
            pct = int(done * 100 // total) if total > 0 else 0
            callback(min(100, max(0, pct)))
        return

    params = [
        p
        for p in sig.parameters.values()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
    if not has_varargs and len(params) == 1:
        pct = int(done * 100 // total) if total > 0 else 0
        callback(min(100, max(0, pct)))
    else:
        callback(done, total)


def reconstruct(
    base,
    wire,
    length: int,
    out,
    release: Release,
    progress=None,
    check=lambda: None,
) -> None:
    received = written = 0
    digest = hashlib.sha256()
    base_size = os.fstat(base.fileno()).st_size

    def read(count: int) -> bytes:
        nonlocal received
        check()
        if count > length - received:
            raise Refused("Неполная разностная поставка.")
        data = wire.read(count)
        received += len(data)
        if progress is not None:
            _notify_progress(progress, received, length)
        if len(data) != count:
            raise Refused("Прервана загрузка изменений.")
        return data

    if read(len(MAGIC)) != MAGIC:
        raise Refused("Неизвестный формат изменений.")
    records = 0
    while received < length:
        kind, offset, size = RECORD.unpack(read(RECORD.size))
        records += 1
        if records > MAX_RECORDS or not (0 < size <= release.size - written):
            raise Refused("Превышен размер пакета или число операций.")
        if kind == 1 and offset + size <= base_size:
            base.seek(offset)
            take = base.read
        elif kind == 0 and offset == 0:
            take = read
        else:
            raise Refused("Недопустимый диапазон изменений.")
        left = size
        while left:
            check()
            chunk = take(min(left, BLOCK))
            if not chunk:
                raise Refused("Исходный архив неполон.")
            out.write(chunk)
            digest.update(chunk)
            left -= len(chunk)
        written += size
    if written != release.size or digest.hexdigest() != release.digest:
        raise Refused("Собранный пакет отличается от подписанного.")


def _interrupt_socket(sock) -> None:
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class Client:
    def __init__(
        self,
        channel: str = CHANNEL,
        profile: Path | None = None,
        install: Path | None = None,
        *,
        port: int | None = None,
        public_key: str | None = None,
        endpoint: str | None = None,
        ssl_context=None,
    ):
        if channel not in KEYS:
            raise Refused("Канал отличается от канала сборки.")
        self.channel = channel
        self.profile = Path(profile).resolve() if profile is not None else None
        self.install = Path(install).resolve() if install is not None else None
        self.public_key = public_key
        self.ssl_context = ssl_context

        resolved_endpoint: str | None = None
        if endpoint is not None:
            resolved_endpoint = normalize_update_endpoint(endpoint, channel=channel, default_port=PORT)
        elif port is not None:
            if type(port) is not int or not (1 <= port <= 65535):
                raise Refused("Недопустимый порт локального сервера обновлений.")
            resolved_endpoint = None if port == PORT else f"http://127.0.0.1:{port}"
        else:
            resolved_endpoint = load_saved_update_endpoint(self.profile, channel=channel, default_port=PORT)

        if resolved_endpoint is None:
            resolved_port = PORT if (port is None or endpoint is not None) else port
            if type(resolved_port) is not int or not (1 <= resolved_port <= 65535):
                raise Refused("Недопустимый порт локального сервера обновлений.")
            self.scheme = "http"
            self.host = "127.0.0.1"
            self.port = resolved_port
            self.base_path = ""
            self.endpoint: str | None = None
        else:
            parsed = urlsplit(resolved_endpoint)
            self.scheme = parsed.scheme.lower()
            self.host = parsed.hostname or "127.0.0.1"
            self.port = parsed.port if parsed.port is not None else (443 if self.scheme == "https" else PORT)
            self.base_path = (parsed.path or "").rstrip("/")
            self.endpoint = resolved_endpoint

        self.is_remote = self.scheme == "https"
        self.stopped = threading.Event()
        self.sock = None
        self.full_retry: str | None = None

    def _build_ssl_context(self) -> ssl.SSLContext:
        if self.ssl_context is not None:
            return self.ssl_context
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.check_hostname = True
        return ctx

    def stop(self) -> None:
        self.stopped.set()
        _interrupt_socket(self.sock)

    @contextmanager
    def response(self, resource: str, timeout: float):
        if self.scheme == "https":
            conn: HTTPConnection = HTTPSConnection(
                self.host,
                self.port,
                timeout=20,
                context=self._build_ssl_context(),
            )
            headers = {
                "Connection": "close",
                "Accept-Encoding": "identity",
                "X-Tunnel-Skip-AntiPhishing-Page": "true",
                "User-Agent": f"SkynetVS-Updater/{VERSION}",
            }
        else:
            conn = HTTPConnection("127.0.0.1", self.port, timeout=4)
            headers = {"Connection": "close"}
        req_path = f"{self.base_path}/v1/{self.channel}/{resource}"
        timer = None
        try:
            conn.connect()
            self.sock = conn.sock
            self.ensure_running()
            timer = threading.Timer(timeout, _interrupt_socket, args=(self.sock,))
            timer.daemon = True
            timer.start()
            conn.request("GET", req_path, headers=headers)
            with conn.getresponse() as reply:
                if reply.status in (301, 302, 303, 307, 308):
                    raise Refused("Сервер обновлений перенаправил запрос; редиректы запрещены.")
                if reply.status == 404:
                    raise Unavailable("Ресурс обновления отсутствует.")
                if reply.status != 200:
                    raise Refused(f"Сервер обновлений вернул HTTP {reply.status}.")
                if reply.getheader("Content-Encoding"):
                    raise Refused("Неподдерживаемая передача пакета.")
                ctype = (reply.getheader("Content-Type") or "").lower()
                if "text/html" in ctype:
                    if resource == "release.json":
                        raise Refused("Туннель вернул HTML-страницу вместо подписанного манифеста.")
                    raise Refused("Туннель вернул HTML-страницу вместо пакета обновления.")
                te = (reply.getheader("Transfer-Encoding") or "").strip()
                if self.scheme == "https":
                    if te:
                        if te.lower() != "chunked":
                            raise Refused("Неподдерживаемая передача пакета.")
                        yield reply, None
                    else:
                        length = reply.getheader("Content-Length", "")
                        if not re.fullmatch(r"[0-9]{1,10}", length):
                            raise Refused("Сервер не подтвердил размер данных.")
                        yield reply, int(length)
                else:
                    if te:
                        raise Refused("Неподдерживаемая передача пакета.")
                    length = reply.getheader("Content-Length", "")
                    if not re.fullmatch(r"[0-9]{1,10}", length):
                        raise Refused("Сервер не подтвердил размер данных.")
                    yield reply, int(length)
        except Refused:
            raise
        except ssl.SSLError as error:
            raise Refused("Не удалось подтвердить TLS-сертификат сервера обновлений.") from error
        except (OSError, HTTPException) as error:
            msg = (
                "Удалённый сервер обновлений недоступен или передача прервана."
                if self.scheme == "https"
                else "Локальный сервер обновлений недоступен или передача прервана."
            )
            raise Refused(msg) from error
        finally:
            if timer is not None:
                timer.cancel()
            conn.close()
            self.sock = None

    def ensure_running(self) -> None:
        if self.stopped.is_set():
            raise Refused("Получение обновления остановлено.")

    def signed_offer(self) -> tuple[bytes, Release]:
        meta_timeout = 20 if self.scheme == "https" else 10
        with self.response("release.json", meta_timeout) as (reply, length):
            if length is not None:
                if not (0 < length <= META_LIMIT):
                    raise Refused("Некорректный размер описания.")
                raw = reply.read(length)
                if len(raw) != length:
                    raise Refused("Описание выпуска получено не полностью.")
            else:
                chunks = bytearray()
                while len(chunks) <= META_LIMIT:
                    self.ensure_running()
                    part = reply.read(min(4096, META_LIMIT + 1 - len(chunks)))
                    if not part:
                        break
                    chunks.extend(part)
                if not chunks or len(chunks) > META_LIMIT:
                    raise Refused("Некорректный размер описания.")
                raw = bytes(chunks)
            head = raw.lstrip()[:16].lower()
            if head.startswith((b"<!doctype html", b"<html")):
                raise Refused("Туннель вернул HTML-страницу вместо подписанного манифеста.")
        return raw, verify(raw, self.channel, public_key=self.public_key)

    def check(self) -> Release:
        return self.signed_offer()[1]

    def installed_archive(self) -> tuple[Path, str] | None:
        if self.install is None:
            return None
        store = packages(create=False, channel=self.channel)
        if store is None:
            return None
        slot = self.install.parent
        if (
            self.install.name != "app"
            or not re.fullmatch(r"[0-9a-f]{20}", slot.name)
            or not re.fullmatch(r"[0-9a-f]{24}", slot.parent.name)
            or slot.parent.parent != store.resolve()
            and slot.parent.parent != store
        ):
            return None
        try:
            path = plain(slot / "source.zip")
            if path.resolve(strict=True) != path:
                return None
            release = verify(
                bounded(slot / "release.json", META_LIMIT),
                self.channel,
                installed=True,
                public_key=self.public_key,
            )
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

    def transfer(self, current: Release, out, progress) -> None:
        self.last_transfer_mode = "full"
        xfer_timeout = 600 if self.scheme == "https" else 90
        base = self.installed_archive() if self.full_retry != current.digest else None
        if base is not None:
            path, digest = base
            try:
                with self.response(f"{current.digest}-{digest}.delta", xfer_timeout) as (reply, length):
                    if length is not None:
                        if 0 < length < current.size:
                            with path.open("rb") as stream:
                                reconstruct(stream, reply, length, out, current, progress, self.ensure_running)
                            self.last_transfer_mode = "delta"
                            return
                    else:
                        spool_dir = Path(out.name).parent
                        spool_path = None
                        try:
                            with tempfile.NamedTemporaryFile(
                                dir=spool_dir, prefix=".delta-", suffix=".part", delete=False
                            ) as spool:
                                spool_path = Path(spool.name)
                                delta_received = 0
                                while True:
                                    self.ensure_running()
                                    chunk = reply.read(256 * 1024)
                                    if not chunk:
                                        break
                                    delta_received += len(chunk)
                                    if delta_received >= current.size:
                                        raise Refused("Размер разностной поставки превышает размер полного пакета.")
                                    spool.write(chunk)
                                    if progress is not None:
                                        _notify_progress(progress, delta_received, current.size)
                                spool.flush()
                                if delta_received == 0:
                                    raise Refused("Пустая разностная поставка.")
                                spool.seek(0)
                                with path.open("rb") as stream:
                                    reconstruct(
                                        stream,
                                        spool,
                                        delta_received,
                                        out,
                                        current,
                                        progress,
                                        self.ensure_running,
                                    )
                                self.last_transfer_mode = "delta"
                                return
                        finally:
                            if spool_path is not None:
                                spool_path.unlink(missing_ok=True)
            except Unavailable:
                pass
            except (ValueError, OSError) as exc:
                self.ensure_running()
                self.full_retry = current.digest
                raise Refused(
                    "Изменения не получены или не прошли проверку. Повторите загрузку для получения полного пакета."
                ) from exc

        with self.response(current.digest + ".zip", xfer_timeout) as (reply, length):
            if length is not None and length != current.size:
                raise Refused("Размер пакета отличается от подписанного.")
            digest = hashlib.sha256()
            left = current.size
            while left:
                self.ensure_running()
                block = reply.read(min(left, 256 * 1024))
                if not block:
                    raise Refused("Пакет получен не полностью.")
                left -= len(block)
                digest.update(block)
                out.write(block)
                if progress is not None:
                    _notify_progress(progress, current.size - left, current.size)
            if length is None:
                self.ensure_running()
                if reply.read(1):
                    raise Refused("Размер пакета превышает подписанный.")
            if digest.hexdigest() != current.digest:
                raise Refused("SHA-256 пакета отличается от подписанного.")

    def download(self, offered: Release, progress=None) -> Path:
        current = self.check()
        if offered != current or numeric_version(current.version) <= numeric_version(VERSION):
            raise Refused("Предложение изменилось. Проверьте обновления снова.")
        store = packages(create=True, channel=self.channel)
        assert store is not None
        folder = store / "downloads"
        checked(folder)
        folder.mkdir(parents=True, exist_ok=True)
        resolved = folder.resolve(strict=True)
        guards = [p for p in (self.profile, self.install) if p is not None]
        if resolved != folder.resolve() or any(
            resolved.is_relative_to(p) or p.is_relative_to(resolved) for p in guards
        ):
            raise Refused("Недопустимое расположение каталога загрузок.")
        target = folder / f"SkynetVS-{current.version}-{current.digest[:16]}.zip"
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
            os.replace(tmp, target)
            prune_downloads(folder, current, channel=self.channel)
            return target
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)


def prune_downloads(folder: Path, current: Release, *, channel: str = CHANNEL) -> None:
    """Prune only aged transport cache entries. Slots and model stores are independent."""
    store = packages(create=False, channel=channel)
    if store is None or folder != store / "downloads" or folder.resolve() != folder:
        return
    try:
        for path in folder.iterdir():
            try:
                if path.resolve() != path or not path.is_file():
                    continue
                age = time.time() - path.stat().st_mtime
                if re.fullmatch(r"[.](?:download|delta)-[a-z0-9_]{8}[.]part", path.name) and age > 7 * 86400:
                    path.unlink()
                    continue
                match = re.fullmatch(r"SkynetVS-([0-9.]+)-[0-9a-f]{16}[.]zip", path.name)
                if match and age > 31 * 86400 and numeric_version(match[1]) < numeric_version(current.version):
                    path.unlink()
            except (OSError, ValueError):
                continue
    except OSError:
        pass
