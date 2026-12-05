"""Private, side-by-side installation slots. No archive-defined commands or profile writes."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

from modules.desktop_release import CHANNEL
from modules.desktop_installation import packages
from modules.desktop_updates import LIMIT, META_LIMIT, Refused, numeric_version, verify


def plain(path):
    if path.is_symlink() or path.is_junction() or (path.exists() and
            path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise Refused("Недопустимая ссылка в каталоге установки.")
    return path


def bounded(path, limit):
    with plain(path).open("rb") as f:
        data = f.read(limit+1)
    if len(data) > limit:
        raise Refused("Некорректный размер служебного файла.")
    return data


def write_json(path, obj):
    tmp = path.with_name("."+uuid4().hex+".tmp")
    try:
        with tmp.open("x", encoding="utf8") as f:
            json.dump(obj,f,ensure_ascii=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path):
    return json.loads(bounded(path,8192))


def slot_id(value):
    if value != "base" and (type(value) is not str or not re.fullmatch("[0-9a-f]{64}",value)):
        raise Refused("Некорректная запись выбора версии.")
    return value


def members(z):
    infos=z.infolist()
    if not 2 <= len(infos) <= 4096 or sum(i.file_size for i in infos)>1024**3:
        raise Refused("Архив превышает бюджет распаковки.")
    result={}
    roots=set()
    used=set()
    for i in infos:
        parts=i.orig_filename.split("/")
        if len(parts)<2 or len(parts)>24 or len(i.orig_filename)>230:
            raise Refused("Некорректный путь в пакете.")
        for part in parts:
            if (not re.fullmatch("[A-Za-z0-9_+(). -]+",part) or part.endswith((".", " "))
                    or re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",part)):
                raise Refused("Недопустимое имя файла в пакете.")
        roots.add(parts[0])
        rel="/".join(parts[1:])
        if (len(roots)!=1 or rel.lower() in used or
                (rel!="SkynetVS.exe" and not rel.startswith("_internal/")) or
                i.flag_bits & 1 or i.compress_type not in (ZIP_DEFLATED,ZIP_STORED) or
                i.external_attr >> 28 not in (0,8) or i.external_attr & 0x410 or i.file_size > LIMIT):
            raise Refused("Неподдерживаемое содержимое архива.")
        used.add(rel.lower())
        result[rel]=i
    if not {"SkynetVS.exe","_internal/desktop-build.json"} <= result.keys():
        raise Refused("Комплект программы неполон.")
    return result


def inspect_archive(archive, app, release, *, extract):
    with plain(archive).open("rb") as raw:
        if os.fstat(raw.fileno()).st_size!=release.size or hashlib.file_digest(raw,"sha256").hexdigest()!=release.digest:
            raise Refused("SHA-256 или размер ZIP отличается от подписанного.")
        raw.seek(0)
        with ZipFile(raw) as z:
            files=members(z)
            if any(len(str(app/rel)) >= 259 for rel in files):
                raise Refused("Слишком длинный путь установки. Нужен более короткий локальный каталог.")
            info=files["_internal/desktop-build.json"]
            if info.file_size>65536:
                raise Refused("Некорректная квитанция сборки.")
            receipt=json.loads(z.read(info))
            if (receipt.get("tree")!=release.tree or receipt.get("version")!="Desktop Preview "+release.version or
                    type(receipt.get("profile_schema")) is not int or receipt["profile_schema"]!=1 or
                    receipt.get("channel") != CHANNEL or
                    type(receipt.get("install_protocol")) is not int or receipt["install_protocol"]!=2):
                raise Refused("Пакет несовместим с форматом установки или профиля.")
            if not extract:
                actual=set()
                for path in plain(app).rglob("*"):
                    plain(path)
                    if path.is_file():
                        actual.add(path.relative_to(app).as_posix())
                if actual!=files.keys():
                    raise Refused("Состав установленной версии изменился.")
            for rel, item in files.items():
                dest=app/rel
                with z.open(item) as source:
                    if extract:
                        dest.parent.mkdir(parents=True,exist_ok=True)
                        with dest.open("xb") as target:
                            shutil.copyfileobj(source,target,256*1024)
                    else:
                        with plain(dest).open("rb") as target:
                            if hashlib.file_digest(source,"sha256").digest()!=hashlib.file_digest(target,"sha256").digest():
                                raise Refused("Файлы установленной версии изменились.")


class Slots:
    def __init__(self, base, profile, channel):
        self.base=base.resolve()
        self.channel=channel
        self.profile=profile.resolve()
        identity = "\n".join((os.path.normcase(str(self.base)),channel,os.path.normcase(str(self.profile))))
        key = hashlib.sha256(identity.encode("utf8")).hexdigest()[:24]
        if channel != CHANNEL:
            raise Refused("Недопустимый канал установки.")
        self.root=packages()/key
        if any(self.root.is_relative_to(p) or p.is_relative_to(self.root) for p in (self.base.parent,self.profile)):
            raise Refused("Каталог версий пересекается с приложением или профилем.")
        for parent in (*reversed(self.root.parents),self.root):
            plain(parent)
        self.root.mkdir(parents=True,exist_ok=True)

    def state(self):
        path=self.root/"active.json"
        if not path.exists():
            return {"active":"base","previous":None}
        data=read_json(path)
        return dict(active=slot_id(data["active"]),previous=slot_id(data["previous"]) if data["previous"] is not None else None)

    def commit(self, active, previous):
        write_json(self.root/"active.json",dict(active=slot_id(active),previous=slot_id(previous) if previous is not None else None))

    def resolve(self, tag):
        from modules.desktop_release import VERSION
        if slot_id(tag)=="base":
            return self.base, VERSION
        folder=plain(self.root/tag[:20])
        rel=verify(bounded(folder/"release.json",META_LIMIT),self.channel,installed=True)
        if numeric_version(rel.version)<=numeric_version(VERSION):
            raise Refused("Базовый установщик уже содержит более новую или ту же версию.")
        if rel.digest!=tag:
            raise Refused("Неверная идентичность слота.")
        inspect_archive(folder/"source.zip",folder/"app",rel,extract=False)
        return folder/"app/SkynetVS.exe",rel.version

    def prepare(self, client, digest, version):
        raw,release=client.signed_offer()
        if release.digest!=slot_id(digest) or numeric_version(release.version)<=numeric_version(version):
            raise Refused("Предложение изменилось или версия не новее установленной.")
        cache=packages()/"downloads"
        path=cache/f"SkynetVS-{release.version}-{digest[:16]}.zip"
        if path.resolve()!=path:
            raise Refused("Недопустимый путь к загруженному пакету.")
        stage=Path(tempfile.mkdtemp(prefix=".prepare-"+uuid4().hex[:8]+"-",dir=self.root))
        try:
            with plain(path).open("rb") as src, (stage/"source.zip").open("xb") as dst:
                if os.fstat(src.fileno()).st_size!=release.size:
                    raise Refused("Размер ZIP отличается от подписанного.")
                left=release.size
                while left:
                    block=src.read(min(left,256*1024))
                    if not block:
                        raise Refused("Неполный ZIP.")
                    dst.write(block)
                    left-=len(block)
            (stage/"release.json").write_bytes(raw)
            inspect_archive(stage/"source.zip",stage/"app",release,extract=True)
            final=self.root/digest[:20]
            if final.exists():
                self.resolve(digest)
            else:
                stage.rename(final)
            return release
        finally:
            if stage.exists():
                shutil.rmtree(stage)
