"""Content checks for explicitly declared local files. No directory discovery by default."""
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import stat
import unicodedata

if os.name == "nt":
    import ctypes


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def relative(path):
    name = path.replace("\\", "/")
    for part in name.split("/"):
        if (not part or part.endswith((".", " ")) or part != part.strip()
                or not part.isprintable() or part.casefold() == ".git"
                or re.search(r'[<>:"|?*~]', part)
                or re.match(r"^(aux|con|prn|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³]) *(\.|$)",
                            part.casefold())):
            raise ValueError(f"Недопустимый относительный путь: {path!r}")
    return name


def scope(path):
    return unicodedata.normalize("NFC", relative(path)).casefold()


def identity(info):
    # Windows infers execute bits from a path extension but not from an open handle.
    return (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode), info.st_nlink,
            info.st_size, info.st_mtime_ns)


def inspect_path(path):
    if os.name == "nt":
        # lstat alone can resolve some reparse tags on Windows.
        attributes = ctypes.windll.kernel32.GetFileAttributesW(str(path))
        if attributes == -1:
            raise ctypes.WinError()
        if attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"Ссылка или точка повторной обработки: {path}")
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError(f"Ссылка или точка повторной обработки: {path}")
    if not stat.S_ISDIR(info.st_mode) and not (stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
        raise ValueError(f"Требуется обычный файл без дополнительных ссылок: {path}")
    return info


def local_path(value):
    path = Path(value)
    if not path.is_absolute() or path == path.parent or ".." in path.parts:
        raise ValueError("Нужен абсолютный путь к отдельному локальному каталогу")
    if os.name == "nt":
        if (not re.fullmatch("[a-zA-Z]:", path.drive)
                or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6)):
            raise ValueError("Нужен локальный диск")
    for part in path.parts[1:]:
        relative(part)
    return path


def root_info(value):
    path = local_path(value)
    for folder in (*reversed(path.parents), path):
        info = inspect_path(folder)
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"Не каталог: {folder}")
    return dict(path=str(path.resolve(strict=True)), device=info.st_dev, inode=info.st_ino)


def scan(root, names):
    """Include actual entry names (including case), empty directories and content."""
    base = Path(root["path"])
    entries, observed = {}, {}

    def unchanged(path, before):
        if identity(inspect_path(path)) != before:
            raise ValueError(f"Изменение при чтении {path}, повторите снимок")

    def visit(path):
        key = relative(path.relative_to(base).as_posix())
        before = identity(inspect_path(path))
        if str(path.resolve(strict=True)) != str(path):
            raise ValueError(f"Путь не совпадает с именем на диске: {key}")
        observed[key] = before
        if stat.S_ISDIR(before[2]):
            entries[key] = None
            for child in path.iterdir():
                visit(child)
        else:
            with path.open("rb") as stream:
                if identity(os.fstat(stream.fileno())) != before:
                    raise ValueError(f"Подмена {key}, повторите снимок")
                if str(path.resolve(strict=True)) != str(path):
                    raise ValueError(f"Изменение пути {key}, повторите снимок")
                entries[key] = file_digest(stream, "sha256").hexdigest()
        unchanged(path, before)

    for name in names:
        path = base
        for part in relative(name).split("/"):
            path = path / part
            inspect_path(path)
        visit(path)
    return digest(entries), observed


def snapshots(root, groups, kinds=None):
    """Two complete passes. One unreadable set must not disable unrelated work."""
    groups = set(tuple(names) for names in groups if names)
    result, errors = {(): None}, {}
    if not groups:
        return result, errors
    first = {}
    for attempt in range(2):
        for names in sorted(groups):
            if names in errors:
                continue
            try:
                if root_info(root["path"]) != root:
                    raise ValueError("Изменился согласованный корень")
                sample = scan(root, names)
                if root_info(root["path"]) != root:
                    raise ValueError("Подмена корня, повторите снимок")
                if attempt and sample != first[names]:
                    raise ValueError("Изменение при сверке, повторите снимок")
                first[names] = sample
                result[names] = sample[0]
            except (OSError, ValueError, RecursionError) as exc:
                if kinds is not None:
                    kinds[names] = ("отсутствует" if isinstance(exc, FileNotFoundError) else
                                    "ошибка доступа" if isinstance(exc, PermissionError)
                                    or getattr(exc, "winerror", None) in (5, 32, 33) else "невозможно")
                result.pop(names, None)
                errors[names] = f"Снимок недоступен, повторите сверку: {exc}"
    return result, errors


def writable(root, names):
    """Check existing ancestors before granting a scoped write, including junctions."""
    if not names:
        return
    if not root or root_info(root["path"]) != root:
        raise ValueError("Нет согласованного корня записи")
    for name in names:
        current = Path(root["path"])
        for part in relative(name).split("/"):
            current /= part
            try:
                mode = inspect_path(current).st_mode
            except FileNotFoundError:
                break
            if str(current.resolve(strict=True)) != str(current):
                raise ValueError(f"Физический путь не совпадает с заявленным: {name}")
            if not stat.S_ISDIR(mode) and current != Path(root["path"]) / name:
                raise ValueError(f"Родитель не каталог: {name}")
