"""Pinned, independently deliverable small model. Never place model data in an app slot."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from zipfile import ZipFile

from modules.desktop_assets import ASSETS
from modules.desktop_installation import checked
from modules.desktop_release import CHANNEL

PREFIX = "models/model_small/"
FILES = {p.removeprefix(PREFIX): digest for p, digest in ASSETS.items() if p.startswith(PREFIX)}
IDENTITY = hashlib.sha256(json.dumps(FILES, sort_keys=True).encode()).hexdigest()
RESOURCE = f"model-{IDENTITY}.zip"
LIMIT = 96 << 20


def location():
    return Path(os.environ["LOCALAPPDATA"]) / "SkynetVS-Models" / CHANNEL / "small" / IDENTITY


def verify(folder):
    if folder.resolve(strict=True) != folder:
        raise ValueError("Недопустимый путь модели.")
    for name, digest in FILES.items():
        path = folder / name
        if path.resolve(strict=True) != path:
            raise ValueError("Недопустимая ссылка в модели.")
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise ValueError("Малая Vosk не соответствует выпуску.")
    for entry in folder.rglob("*"):
        checked(entry)
        if entry.is_file() and entry.relative_to(folder).as_posix() not in FILES:
            raise ValueError("Посторонний файл в малой модели.")


def ensure(sources, fetch):
    target = location()
    if target.resolve() != target:
        raise ValueError("Недопустимый каталог моделей.")
    if target.exists():
        verify(target)
        return target
    target.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp) / "model"
        stage.mkdir()
        for source in sources:
            try:
                verify(source)
            except (OSError, ValueError):
                continue
            for name in FILES:
                dest = stage / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / name, dest)
            break
        else:
            archive = fetch(Path(temp) / "model.zip")
            with ZipFile(archive) as z:
                if (sorted(z.namelist()) != sorted(FILES)
                        or sum(i.file_size for i in z.infolist()) > LIMIT):
                    raise ValueError("Неподходящий комплект малой Vosk.")
                for name in FILES:
                    dest = stage / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(name) as src, dest.open("xb") as out:
                        shutil.copyfileobj(src, out, 256 * 1024)
        verify(stage)
        try:
            stage.rename(target)
        except FileExistsError:
            verify(target)
    return target


def fetch_model(client, path):
    with client.response(RESOURCE, 30) as (reply, length):
        if not 0 < length <= LIMIT:
            raise ValueError("Размер пакета малой Vosk недопустим.")
        with path.open("xb") as out:
            while length:
                data = reply.read(min(length, 256 * 1024))
                if not data:
                    raise ValueError("Загрузка модели прервана.")
                out.write(data)
                length -= len(data)
    return path

