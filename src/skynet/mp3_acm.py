"""In-process streaming MP3 -> 16-bit mono PCM decoder via Windows msacm32.dll."""
from __future__ import annotations

import array
import ctypes
import ctypes.wintypes as w
from dataclasses import dataclass
import threading


WAVE_FORMAT_PCM = 0x0001
WAVE_FORMAT_MPEGLAYER3 = 0x0055
MPEGLAYER3_ID_MPEG = 1
MPEGLAYER3_FLAG_PADDING_OFF = 2

ACM_STREAMSIZEF_SOURCE = 0x00000000
ACM_STREAMCONVERTF_BLOCKALIGN = 0x0004
ACM_STREAMCONVERTF_START = 0x0010

_SRC_BUFFER_CAP = 16384
_MAX_PRE_HEADER_BYTES = 262144
_DRV_RESERVED = 15 if ctypes.sizeof(ctypes.c_void_p) == 8 else 10

_BITRATES_V1_L3 = (
    0, 32000, 40000, 48000, 56000, 64000, 80000, 96000,
    112000, 128000, 160000, 192000, 224000, 256000, 320000, 0,
)
_BITRATES_V2_L3 = (
    0, 8000, 16000, 24000, 32000, 40000, 48000, 56000,
    64000, 80000, 96000, 112000, 128000, 144000, 160000, 0,
)
_SAMPLE_RATES = {
    3: (44100, 48000, 32000),  # MPEG-1
    2: (22050, 24000, 16000),  # MPEG-2
    0: (11025, 12000, 8000),   # MPEG-2.5
}

_BIND_LOCK = threading.Lock()


class WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("wFormatTag", w.WORD),
        ("nChannels", w.WORD),
        ("nSamplesPerSec", w.DWORD),
        ("nAvgBytesPerSec", w.DWORD),
        ("nBlockAlign", w.WORD),
        ("wBitsPerSample", w.WORD),
        ("cbSize", w.WORD),
    ]


class MPEGLAYER3WAVEFORMAT(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("wfx", WAVEFORMATEX),
        ("wID", w.WORD),
        ("fdwFlags", w.DWORD),
        ("nBlockSize", w.WORD),
        ("nFramesPerBlock", w.WORD),
        ("nCodecDelay", w.WORD),
    ]


class ACMSTREAMHEADER(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("cbStruct", w.DWORD),
        ("fdwStatus", w.DWORD),
        ("dwUser", ctypes.c_size_t),
        ("pbSrc", ctypes.c_void_p),
        ("cbSrcLength", w.DWORD),
        ("cbSrcLengthUsed", w.DWORD),
        ("dwSrcUser", ctypes.c_size_t),
        ("pbDst", ctypes.c_void_p),
        ("cbDstLength", w.DWORD),
        ("cbDstLengthUsed", w.DWORD),
        ("dwDstUser", ctypes.c_size_t),
        ("dwReservedDriver", w.DWORD * _DRV_RESERVED),
    ]


@dataclass(frozen=True)
class Mp3Header:
    offset: int
    version_id: int
    sample_rate: int
    channels: int
    bitrate_bps: int
    block_size: int
    frame_size: int
    samples_per_frame: int


def get_msacm32():
    """Return ctypes.windll.msacm32 if present and callable, else None."""
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    try:
        dll = getattr(windll, "msacm32", None)
    except (AttributeError, OSError):
        return None
    if dll is None:
        return None
    required = (
        "acmStreamOpen",
        "acmStreamSize",
        "acmStreamPrepareHeader",
        "acmStreamConvert",
        "acmStreamUnprepareHeader",
        "acmStreamClose",
    )
    if not all(getattr(dll, name, None) is not None for name in required):
        return None
    return dll


def _bind_msacm32(dll) -> None:
    """Configure ctypes signatures once for real WinDLL functions without breaking test doubles."""
    if not isinstance(dll, ctypes.CDLL):
        return
    with _BIND_LOCK:
        if getattr(dll, "_skynet_bound", False):
            return
        dll.acmStreamOpen.argtypes = [
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_size_t,
            w.DWORD,
        ]
        dll.acmStreamOpen.restype = w.DWORD
        dll.acmStreamSize.argtypes = [
            ctypes.c_void_p,
            w.DWORD,
            ctypes.POINTER(w.DWORD),
            w.DWORD,
        ]
        dll.acmStreamSize.restype = w.DWORD
        dll.acmStreamPrepareHeader.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            w.DWORD,
        ]
        dll.acmStreamPrepareHeader.restype = w.DWORD
        dll.acmStreamConvert.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            w.DWORD,
        ]
        dll.acmStreamConvert.restype = w.DWORD
        dll.acmStreamUnprepareHeader.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            w.DWORD,
        ]
        dll.acmStreamUnprepareHeader.restype = w.DWORD
        dll.acmStreamClose.argtypes = [ctypes.c_void_p, w.DWORD]
        dll.acmStreamClose.restype = w.DWORD
        setattr(dll, "_skynet_bound", True)


def skip_id3v2(buf: bytes | bytearray | memoryview) -> int | None:
    """Return byte offset past leading ID3v2 tag(s), or None if an ID3v2 header is incomplete."""
    pos = 0
    total = len(buf)
    while pos + 3 <= total and bytes(buf[pos:pos + 3]) == b"ID3":
        if pos + 10 > total:
            return None
        b6, b7, b8, b9 = buf[pos + 6], buf[pos + 7], buf[pos + 8], buf[pos + 9]
        if (b6 | b7 | b8 | b9) & 0x80:
            break
        tag_size = (b6 << 21) | (b7 << 14) | (b8 << 7) | b9
        footer = 10 if (buf[pos + 5] & 0x10) else 0
        next_pos = pos + 10 + tag_size + footer
        if next_pos > total:
            return None
        pos = next_pos
    return pos


def parse_mp3_frame(buf: bytes | bytearray | memoryview, pos: int = 0) -> Mp3Header | None:
    """Parse one 4-byte MPEG Layer III frame header at offset pos."""
    if pos < 0 or pos + 4 > len(buf):
        return None
    b0, b1, b2, b3 = buf[pos], buf[pos + 1], buf[pos + 2], buf[pos + 3]
    if b0 != 0xFF or (b1 & 0xE0) != 0xE0:
        return None
    version_id = (b1 >> 3) & 0x03
    if version_id not in _SAMPLE_RATES:
        return None
    layer_id = (b1 >> 1) & 0x03
    if layer_id != 1:  # Layer III only
        return None
    bitrate_idx = (b2 >> 4) & 0x0F
    if bitrate_idx == 0 or bitrate_idx == 15:
        return None
    sr_idx = (b2 >> 2) & 0x03
    if sr_idx == 3:
        return None
    padding = (b2 >> 1) & 0x01
    ch_mode = (b3 >> 6) & 0x03
    channels = 1 if ch_mode == 3 else 2
    bitrate_bps = (_BITRATES_V1_L3 if version_id == 3 else _BITRATES_V2_L3)[bitrate_idx]
    sample_rate = _SAMPLE_RATES[version_id][sr_idx]
    coeff = 144 if version_id == 3 else 72
    samples_per_frame = 1152 if version_id == 3 else 576
    block_size = (coeff * bitrate_bps) // sample_rate
    frame_size = block_size + padding
    if block_size < 4 or frame_size < 4:
        return None
    return Mp3Header(
        offset=pos,
        version_id=version_id,
        sample_rate=sample_rate,
        channels=channels,
        bitrate_bps=bitrate_bps,
        block_size=block_size,
        frame_size=frame_size,
        samples_per_frame=samples_per_frame,
    )


def parse_mp3_header(buf: bytes | bytearray | memoryview) -> Mp3Header | None:
    """Locate the first complete valid MPEG Layer III frame header after optional ID3v2."""
    start = skip_id3v2(buf)
    if start is None:
        return None
    total = len(buf)
    if start + 4 > total:
        return None
    limit = min(total - 3, start + 4096)
    fallback: Mp3Header | None = None
    idx = start
    while idx < limit:
        if buf[idx] == 0xFF and (buf[idx + 1] & 0xE0) == 0xE0:
            hdr = parse_mp3_frame(buf, idx)
            if hdr is not None:
                end = idx + hdr.frame_size
                if end > total:
                    # Wait for the complete first frame when sync is right at stream start.
                    if idx == start and fallback is None:
                        return None
                    idx += 1
                    continue
                if end == total:
                    return hdr
                if end + 4 <= total:
                    nxt = parse_mp3_frame(buf, end)
                    if nxt is not None and nxt.sample_rate == hdr.sample_rate and nxt.version_id == hdr.version_id:
                        return hdr
                    if bytes(buf[end:end + 3]) == b"TAG":
                        return hdr
                elif idx == start:
                    return hdr
                if fallback is None:
                    fallback = hdr
        idx += 1
    return fallback


def _stereo_to_mono_int16(pcm: bytes) -> bytes:
    """Average interleaved stereo 16-bit signed PCM into mono 16-bit signed PCM."""
    even_len = len(pcm) & ~3
    if even_len <= 0:
        return b""
    samples = array.array("h")
    samples.frombytes(pcm[:even_len])
    mono = array.array("h", ((samples[i] + samples[i + 1]) >> 1 for i in range(0, len(samples), 2)))
    return mono.tobytes()


class _AcmMp3Decoder:
    """Streaming MP3 -> 16-bit mono PCM decoder backed by Windows msacm32.dll."""

    def __init__(self, *, dll=None, src_cap: int = _SRC_BUFFER_CAP):
        self._dll = dll if dll is not None else get_msacm32()
        self._src_cap = max(4096, int(src_cap))
        self._dst_cap = 0
        self._handle: ctypes.c_void_p | None = None
        self._header_struct: ACMSTREAMHEADER | None = None
        self._src_buf = None
        self._dst_buf = None
        self._prepared = False
        self._started = False
        self._closed = False
        self._pending = bytearray()
        self.header: Mp3Header | None = None
        self.sample_rate: int | None = None
        self.channels: int | None = None
        self.output_channels: int = 1

    @property
    def opened(self) -> bool:
        return self._handle is not None

    @property
    def closed(self) -> bool:
        return self._closed

    def __enter__(self) -> "_AcmMp3Decoder":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _open(self, hdr: Mp3Header) -> None:
        if self._dll is None:
            raise OSError("msacm32_unavailable")
        _bind_msacm32(self._dll)

        src = MPEGLAYER3WAVEFORMAT()
        src.wfx.wFormatTag = WAVE_FORMAT_MPEGLAYER3
        src.wfx.nChannels = hdr.channels
        src.wfx.nSamplesPerSec = hdr.sample_rate
        src.wfx.nAvgBytesPerSec = max(1, hdr.bitrate_bps // 8)
        src.wfx.nBlockAlign = 1
        src.wfx.wBitsPerSample = 0
        src.wfx.cbSize = 12
        src.wID = MPEGLAYER3_ID_MPEG
        src.fdwFlags = MPEGLAYER3_FLAG_PADDING_OFF
        src.nBlockSize = hdr.block_size
        src.nFramesPerBlock = 1
        src.nCodecDelay = 0

        dst = WAVEFORMATEX()
        dst.wFormatTag = WAVE_FORMAT_PCM
        dst.nChannels = hdr.channels
        dst.nSamplesPerSec = hdr.sample_rate
        dst.wBitsPerSample = 16
        dst.nBlockAlign = hdr.channels * 2
        dst.nAvgBytesPerSec = hdr.sample_rate * dst.nBlockAlign
        dst.cbSize = 0

        handle = ctypes.c_void_p()
        rc = int(self._dll.acmStreamOpen(
            ctypes.byref(handle),
            None,
            ctypes.byref(src),
            ctypes.byref(dst),
            None,
            0,
            0,
            0,
        ))
        if rc != 0 or not handle.value:
            raise OSError(f"acmStreamOpen_failed:{rc}")
        self._handle = handle
        try:
            dst_size = w.DWORD(0)
            rc_sz = int(self._dll.acmStreamSize(
                self._handle,
                self._src_cap,
                ctypes.byref(dst_size),
                ACM_STREAMSIZEF_SOURCE,
            ))
            if rc_sz != 0 or dst_size.value == 0:
                raise OSError(f"acmStreamSize_failed:{rc_sz}")
            self._dst_cap = max(int(dst_size.value), 65536)
            self._src_buf = ctypes.create_string_buffer(self._src_cap)
            self._dst_buf = ctypes.create_string_buffer(self._dst_cap)

            sh = ACMSTREAMHEADER()
            sh.cbStruct = ctypes.sizeof(ACMSTREAMHEADER)
            sh.pbSrc = ctypes.addressof(self._src_buf)
            sh.cbSrcLength = self._src_cap
            sh.pbDst = ctypes.addressof(self._dst_buf)
            sh.cbDstLength = self._dst_cap

            rc_prep = int(self._dll.acmStreamPrepareHeader(self._handle, ctypes.byref(sh), 0))
            if rc_prep != 0:
                raise OSError(f"acmStreamPrepareHeader_failed:{rc_prep}")
            self._header_struct = sh
            self._prepared = True
            self.header = hdr
            self.sample_rate = hdr.sample_rate
            self.channels = hdr.channels
        except BaseException:
            self.close()
            raise

    def _convert_slice(self, data: bytes | bytearray | memoryview, *, flags: int) -> tuple[int, bytes]:
        if self._handle is None or self._header_struct is None or not self._prepared:
            raise ValueError("acm_stream_not_open")
        src_len = len(data)
        if src_len > self._src_cap:
            raise ValueError("acm_chunk_oversize")
        if src_len > 0:
            ctypes.memmove(self._src_buf, bytes(data), src_len)
        sh = self._header_struct
        sh.cbSrcLength = src_len
        sh.cbSrcLengthUsed = 0
        sh.cbDstLength = self._dst_cap
        sh.cbDstLengthUsed = 0
        rc = int(self._dll.acmStreamConvert(self._handle, ctypes.byref(sh), flags))
        if rc != 0:
            raise OSError(f"acmStreamConvert_failed:{rc}")
        used_src = int(sh.cbSrcLengthUsed)
        used_dst = int(sh.cbDstLengthUsed)
        if used_src > src_len or used_dst > self._dst_cap:
            raise ValueError("acm_invalid_used_length")
        self._started = True
        pcm = self._dst_buf.raw[:used_dst] if used_dst > 0 else b""
        if pcm and self.channels == 2:
            pcm = _stereo_to_mono_int16(pcm)
        return used_src, pcm

    def _whole_frames_end(self) -> int:
        """Return byte length of complete contiguous MP3 frames at the front of _pending."""
        buf = self._pending
        total = len(buf)
        pos = 0
        while pos + 4 <= total:
            if pos == 0 and total >= 128 and bytes(buf[:3]) == b"TAG" and total == 128:
                return 0
            hdr = parse_mp3_frame(buf, pos)
            if hdr is None:
                if pos > 0:
                    break
                # Resync past corrupted/padding bytes before next valid frame header.
                sync = -1
                limit = total - 3
                for idx in range(1, limit):
                    if buf[idx] == 0xFF and (buf[idx + 1] & 0xE0) == 0xE0 and parse_mp3_frame(buf, idx) is not None:
                        sync = idx
                        break
                if sync > 0:
                    del buf[:sync]
                    total = len(buf)
                    continue
                if total > 4096:
                    del buf[:-3]
                return 0
            if pos + hdr.frame_size > total:
                break
            if pos > 0 and pos + hdr.frame_size > self._src_cap:
                break
            pos += hdr.frame_size
            if pos >= self._src_cap:
                break
        return pos

    def feed(self, mp3_bytes: bytes) -> bytes:
        """Feed arbitrary MP3 bytes and return any newly decoded 16-bit mono PCM."""
        if self._closed:
            raise ValueError("decoder_closed")
        if not mp3_bytes:
            return b""
        self._pending.extend(mp3_bytes)
        if self._handle is None:
            hdr = parse_mp3_header(self._pending)
            if hdr is None:
                if len(self._pending) > _MAX_PRE_HEADER_BYTES and skip_id3v2(self._pending) is not None:
                    raise ValueError("invalid_mp3_header")
                return b""
            if hdr.offset > 0:
                del self._pending[:hdr.offset]
            self._open(hdr)

        out = bytearray()
        while True:
            chunk_end = self._whole_frames_end()
            if chunk_end <= 0:
                break
            flags = ACM_STREAMCONVERTF_BLOCKALIGN
            if not self._started:
                flags |= ACM_STREAMCONVERTF_START
            used_src, pcm = self._convert_slice(memoryview(self._pending)[:chunk_end], flags=flags)
            if pcm:
                out.extend(pcm)
            if used_src <= 0:
                break
            del self._pending[:used_src]
        return bytes(out)

    def flush(self) -> bytes:
        """Decode any remaining buffered MP3 tail and flush codec delay samples."""
        if self._closed:
            return b""
        if self._handle is None:
            if not self._pending:
                return b""
            hdr = parse_mp3_header(self._pending)
            if hdr is None:
                raise ValueError("invalid_mp3_header")
            if hdr.offset > 0:
                del self._pending[:hdr.offset]
            self._open(hdr)

        out = bytearray()
        # Drain any remaining complete frames first.
        while True:
            chunk_end = self._whole_frames_end()
            if chunk_end <= 0:
                break
            flags = ACM_STREAMCONVERTF_BLOCKALIGN
            if not self._started:
                flags |= ACM_STREAMCONVERTF_START
            used_src, pcm = self._convert_slice(memoryview(self._pending)[:chunk_end], flags=flags)
            if pcm:
                out.extend(pcm)
            if used_src <= 0:
                break
            del self._pending[:used_src]

        # Drop trailing ID3v1 tag if present, then flush any remaining MP3 bytes with flags=0.
        if len(self._pending) == 128 and bytes(self._pending[:3]) == b"TAG":
            self._pending.clear()
        while self._pending:
            take = min(len(self._pending), self._src_cap)
            used_src, pcm = self._convert_slice(memoryview(self._pending)[:take], flags=0)
            if pcm:
                out.extend(pcm)
            if used_src <= 0:
                self._pending.clear()
                break
            del self._pending[:used_src]

        # Final zero-length flush for any remaining codec delay samples.
        if self._started:
            _, pcm = self._convert_slice(b"", flags=0)
            if pcm:
                out.extend(pcm)
        return bytes(out)

    def close(self) -> None:
        """Unprepare ACM header and close HACMSTREAM deterministically without leaking handles."""
        if self._closed and self._handle is None and not self._prepared:
            return
        self._closed = True
        handle = self._handle
        sh = self._header_struct
        prepared = self._prepared
        self._prepared = False
        self._handle = None
        self._header_struct = None
        try:
            if prepared and handle is not None and sh is not None and self._dll is not None:
                sh.cbSrcLength = self._src_cap
                sh.cbDstLength = self._dst_cap
                try:
                    self._dll.acmStreamUnprepareHeader(handle, ctypes.byref(sh), 0)
                except Exception:
                    pass
        finally:
            if handle is not None and self._dll is not None:
                try:
                    self._dll.acmStreamClose(handle, 0)
                except Exception:
                    pass
            self._src_buf = None
            self._dst_buf = None
            self._pending.clear()
