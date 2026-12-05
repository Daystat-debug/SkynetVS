"""Rebuild one bounded ZIP from its installed source archive and a loopback stream."""
import hashlib
import os
import struct

MAGIC = b"SKYZIP1\0"
RECORD = struct.Struct("<BII")
BLOCK = 256 * 1024
MAX_RECORDS = 8194


def reconstruct(base, wire, length, out, release, progress, check):
    received = written = 0
    digest = hashlib.sha256()
    base_size = os.fstat(base.fileno()).st_size

    def read(count):
        nonlocal received
        check()
        if count > length - received:
            raise ValueError("Неполная разностная поставка.")
        data = wire.read(count)
        received += len(data)
        if progress:
            progress(received, length)
        if len(data) != count:
            raise ValueError("Прервана загрузка изменений.")
        return data

    if read(len(MAGIC)) != MAGIC:
        raise ValueError("Неизвестный формат изменений.")
    records = 0
    while received < length:
        kind, offset, size = RECORD.unpack(read(RECORD.size))
        records += 1
        if records > MAX_RECORDS or not 0 < size <= release.size - written:
            raise ValueError("Превышен размер пакета или число операций.")
        if kind == 1 and offset + size <= base_size:
            base.seek(offset)
            take = base.read
        elif kind == 0 and offset == 0:
            take = read
        else:
            raise ValueError("Недопустимый диапазон изменений.")
        left = size
        while left:
            check()
            chunk = take(min(left, BLOCK))
            if not chunk:
                raise ValueError("Исходный архив неполон.")
            out.write(chunk)
            digest.update(chunk)
            left -= len(chunk)
        written += size
    if written != release.size or digest.hexdigest() != release.digest:
        raise ValueError("Собранный пакет отличается от подписанного.")

