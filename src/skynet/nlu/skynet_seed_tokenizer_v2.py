"""Pure-stdlib reversible UTF-8 byte-level BPE tokenizer for Skynet-Seed (`SkynetVS-Own`).

Zero external dependencies or third-party weights (100% Python stdlib).
Base alphabet (266 tokens):
  - 10 innate Skynet special tokens (`0..9`):
      0: `<|pad|>`, 1: `<|bos|>`, 2: `<|eos|>`, 3: `<|system|>`, 4: `<|user|>`,
      5: `<|intent|>`, 6: `<|/intent|>`, 7: `<|assistant|>`, 8: `<|code|>`, 9: `<|/code|>`
  - 256 raw UTF-8 byte tokens (`10..265`: byte value `b` -> token ID `b + 10`)
  - Learned BPE merges from scratch (`266 .. vocab_size - 1`, default `8192`, backwards-compatible with `4096`, up to `32768`).
  - Neuro-symbolic reflex tags `<|calc|>...<|/calc|>` atomicized cleanly in pre-tokenization and stripped from visible streams.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import heapq
import json
import os
from pathlib import Path
import re
from typing import Iterable, Sequence

TOKENIZER_SCHEMA = "skynet-seed-bpe-v1"
TOKENIZER_LICENSE = "SkynetVS-Own"

PAD_TOKEN = "<|pad|>"
BOS_TOKEN = "<|bos|>"
EOS_TOKEN = "<|eos|>"
SYSTEM_TOKEN = "<|system|>"
USER_TOKEN = "<|user|>"
INTENT_OPEN_TOKEN = "<|intent|>"
INTENT_CLOSE_TOKEN = "<|/intent|>"
ASSISTANT_TOKEN = "<|assistant|>"
CODE_OPEN_TOKEN = "<|code|>"
CODE_CLOSE_TOKEN = "<|/code|>"
CALC_OPEN_TOKEN = "<|calc|>"
CALC_CLOSE_TOKEN = "<|/calc|>"

PAD_ID = 0
BOS_ID = 1
EOS_ID = 2
SYSTEM_ID = 3
USER_ID = 4
INTENT_OPEN_ID = 5
INTENT_CLOSE_ID = 6
ASSISTANT_ID = 7
CODE_OPEN_ID = 8
CODE_CLOSE_ID = 9

SPECIAL_TOKENS_V1: tuple[str, ...] = (
    PAD_TOKEN,
    BOS_TOKEN,
    EOS_TOKEN,
    SYSTEM_TOKEN,
    USER_TOKEN,
    INTENT_OPEN_TOKEN,
    INTENT_CLOSE_TOKEN,
    ASSISTANT_TOKEN,
    CODE_OPEN_TOKEN,
    CODE_CLOSE_TOKEN,
)
SPECIAL_TOKEN_TO_ID: dict[str, int] = {tok: idx for idx, tok in enumerate(SPECIAL_TOKENS_V1)}
ID_TO_SPECIAL_TOKEN: dict[int, str] = {idx: tok for idx, tok in enumerate(SPECIAL_TOKENS_V1)}

BYTE_TOKEN_OFFSET = 10
NUM_RAW_BYTES = 256
BASE_VOCAB_SIZE = BYTE_TOKEN_OFFSET + NUM_RAW_BYTES  # 266
LEGACY_STAGE0_VOCAB_SIZE = 4096
DEFAULT_STAGE0_VOCAB_SIZE = 8192
MAX_SUPPORTED_VOCAB_SIZE = 32768

_SPECIAL_SPLIT_RE = re.compile(
    "(" + "|".join(re.escape(tok) for tok in SPECIAL_TOKENS_V1) + ")"
)
_CALC_BLOCK_STRIP_RE = re.compile(r"<\|calc\|>[\s\S]*?<\|/calc\|>")

# Lossless pre-tokenizer partitioning all Unicode text into neuro-symbolic `<|calc|>` tags,
# words (with optional single leading ASCII space), 1..3-digit number groups, punctuation runs, and whitespace runs.
_PRETOKENIZE_RE = re.compile(
    r"<\|/?calc\|>| ?[А-Яа-яЁёA-Za-z]+| ?[0-9]{1,3}| ?[^\sА-Яа-яЁёA-Za-z0-9]+|\s+"
)


def _check_safe_file_target(path: Path) -> None:
    p = Path(path)
    for anc in (p, *p.parents):
        if os.path.lexists(anc):
            if anc.is_symlink():
                raise ValueError(f"symlink_rejected: {anc}")
            is_junc = getattr(anc, "is_junction", None)
            if callable(is_junc) and is_junc():
                raise ValueError(f"junction_rejected: {anc}")
            if getattr(os.lstat(anc), "st_file_attributes", 0) & 0x400:
                raise ValueError(f"reparse_point_rejected: {anc}")


class SkynetSeedTokenizerV1:
    """Reversible UTF-8 byte-level BPE tokenizer trained from scratch on Russian/code texts."""

    def __init__(
        self,
        merges: Sequence[tuple[int, int]] = (),
        *,
        target_vocab_size: int = DEFAULT_STAGE0_VOCAB_SIZE,
    ) -> None:
        if int(target_vocab_size) < BASE_VOCAB_SIZE or int(target_vocab_size) > MAX_SUPPORTED_VOCAB_SIZE:
            raise ValueError(
                f"vocab_size must be in [{BASE_VOCAB_SIZE}, {MAX_SUPPORTED_VOCAB_SIZE}], got {target_vocab_size}"
            )
        max_merges = int(target_vocab_size) - BASE_VOCAB_SIZE
        clean_merges: list[tuple[int, int]] = []
        token_bytes: list[bytes] = [b""] * BYTE_TOKEN_OFFSET + [bytes([b]) for b in range(NUM_RAW_BYTES)]
        merge_ranks: dict[tuple[int, int], tuple[int, int]] = {}

        for rank, pair in enumerate(merges):
            if rank >= max_merges:
                break
            a, b = int(pair[0]), int(pair[1])
            cur_max = len(token_bytes)
            if not (BYTE_TOKEN_OFFSET <= a < cur_max and BYTE_TOKEN_OFFSET <= b < cur_max):
                raise ValueError(f"invalid_bpe_merge_pair_at_{rank}: ({a}, {b})")
            pair_key = (a, b)
            if pair_key in merge_ranks:
                raise ValueError(f"duplicate_bpe_merge_pair_at_{rank}: ({a}, {b})")
            new_id = len(token_bytes)
            token_bytes.append(token_bytes[a] + token_bytes[b])
            clean_merges.append(pair_key)
            merge_ranks[pair_key] = (rank, new_id)

        self._merges: tuple[tuple[int, int], ...] = tuple(clean_merges)
        self._token_bytes: tuple[bytes, ...] = tuple(token_bytes)
        self._merge_ranks: dict[tuple[int, int], tuple[int, int]] = merge_ranks
        self._target_vocab_size: int = max(int(target_vocab_size), len(token_bytes))
        self._chunk_cache: dict[bytes, tuple[int, ...]] = {}

    @property
    def vocab_size(self) -> int:
        """Effective vocabulary dimension for model embeddings (`>= actual_vocab_size`)."""
        return self._target_vocab_size

    @property
    def actual_vocab_size(self) -> int:
        """Exact count of active tokens (`266 + len(merges)`)."""
        return len(self._token_bytes)

    @property
    def merges(self) -> tuple[tuple[int, int], ...]:
        return self._merges

    @property
    def pad_id(self) -> int:
        return PAD_ID

    @property
    def bos_id(self) -> int:
        return BOS_ID

    @property
    def eos_id(self) -> int:
        return EOS_ID

    @property
    def intent_open_id(self) -> int:
        return INTENT_OPEN_ID

    @property
    def intent_close_id(self) -> int:
        return INTENT_CLOSE_ID

    @property
    def assistant_id(self) -> int:
        return ASSISTANT_ID

    @classmethod
    def train_from_texts(
        cls,
        texts: Iterable[str],
        *,
        vocab_size: int = DEFAULT_STAGE0_VOCAB_SIZE,
        min_pair_freq: int = 2,
    ) -> "SkynetSeedTokenizerV1":
        """Train byte-level BPE merges from scratch in < 2.5 s using an inverted word-pair index + lazy heap."""
        target_vs = int(vocab_size)
        if target_vs < BASE_VOCAB_SIZE or target_vs > MAX_SUPPORTED_VOCAB_SIZE:
            raise ValueError(
                f"vocab_size must be in [{BASE_VOCAB_SIZE}, {MAX_SUPPORTED_VOCAB_SIZE}], got {vocab_size}"
            )
        min_freq = max(1, int(min_pair_freq))
        max_merges = target_vs - BASE_VOCAB_SIZE
        if max_merges == 0:
            return cls((), target_vocab_size=target_vs)

        chunk_counter: Counter[bytes] = Counter()
        for raw_txt in texts:
            s = str(raw_txt or "")
            if not s:
                continue
            for seg in _SPECIAL_SPLIT_RE.split(s):
                if not seg or seg in SPECIAL_TOKEN_TO_ID:
                    continue
                for piece in _PRETOKENIZE_RE.findall(seg):
                    b_piece = piece.encode("utf-8")
                    if len(b_piece) >= 2:
                        chunk_counter[b_piece] += 1

        words: list[list[int]] = []
        freqs: list[int] = []
        for b_piece, freq in sorted(chunk_counter.items()):
            words.append([b + BYTE_TOKEN_OFFSET for b in b_piece])
            freqs.append(int(freq))

        pair_counts: dict[tuple[int, int], int] = defaultdict(int)
        pair_words: dict[tuple[int, int], set[int]] = defaultdict(set)
        for w_idx, seq in enumerate(words):
            f = freqs[w_idx]
            for i in range(len(seq) - 1):
                p = (seq[i], seq[i + 1])
                pair_counts[p] += f
                pair_words[p].add(w_idx)

        heap: list[tuple[int, int, int]] = [
            (-cnt, p[0], p[1]) for p, cnt in pair_counts.items() if cnt >= min_freq
        ]
        heapq.heapify(heap)

        learned_merges: list[tuple[int, int]] = []
        next_id = BASE_VOCAB_SIZE

        while len(learned_merges) < max_merges and heap:
            best_pair: tuple[int, int] | None = None
            while heap:
                neg_cnt, a, b = heapq.heappop(heap)
                cur_cnt = pair_counts.get((a, b), 0)
                if cur_cnt >= min_freq and -neg_cnt == cur_cnt:
                    best_pair = (a, b)
                    break
            if best_pair is None:
                break

            a, b = best_pair
            new_id = next_id
            next_id += 1
            learned_merges.append(best_pair)

            affected = list(pair_words.pop(best_pair, ()))
            pair_counts.pop(best_pair, None)
            dirty_pairs: set[tuple[int, int]] = set()

            for w_idx in affected:
                seq = words[w_idx]
                if len(seq) < 2:
                    continue
                f = freqs[w_idx]

                # Subtract old pair contributions for this word
                old_local: Counter[tuple[int, int]] = Counter()
                for i in range(len(seq) - 1):
                    old_local[(seq[i], seq[i + 1])] += 1

                # Build merged sequence
                new_seq: list[int] = []
                i = 0
                n = len(seq)
                changed = False
                while i < n:
                    if i + 1 < n and seq[i] == a and seq[i + 1] == b:
                        new_seq.append(new_id)
                        i += 2
                        changed = True
                    else:
                        new_seq.append(seq[i])
                        i += 1
                if not changed:
                    continue

                words[w_idx] = new_seq
                new_local: Counter[tuple[int, int]] = Counter()
                for j in range(len(new_seq) - 1):
                    new_local[(new_seq[j], new_seq[j + 1])] += 1

                for p_old, c_old in old_local.items():
                    if p_old == best_pair:
                        continue
                    c_new = new_local.get(p_old, 0)
                    if c_new != c_old:
                        updated = pair_counts.get(p_old, 0) + (c_new - c_old) * f
                        if updated <= 0:
                            pair_counts.pop(p_old, None)
                        else:
                            pair_counts[p_old] = updated
                            dirty_pairs.add(p_old)
                    if c_new == 0:
                        ws = pair_words.get(p_old)
                        if ws is not None:
                            ws.discard(w_idx)
                            if not ws:
                                pair_words.pop(p_old, None)

                for p_new, c_new in new_local.items():
                    if p_new not in old_local:
                        pair_counts[p_new] = pair_counts.get(p_new, 0) + c_new * f
                        pair_words[p_new].add(w_idx)
                        dirty_pairs.add(p_new)

            for dp in dirty_pairs:
                c = pair_counts.get(dp, 0)
                if c >= min_freq:
                    heapq.heappush(heap, (-c, dp[0], dp[1]))

        return cls(learned_merges, target_vocab_size=target_vs)

    def _encode_chunk_bytes(self, raw_bytes: bytes) -> tuple[int, ...]:
        if not raw_bytes:
            return ()
        if len(raw_bytes) == 1:
            return (raw_bytes[0] + BYTE_TOKEN_OFFSET,)
        cached = self._chunk_cache.get(raw_bytes)
        if cached is not None:
            return cached

        ids = [b + BYTE_TOKEN_OFFSET for b in raw_bytes]
        ranks = self._merge_ranks
        if ranks:
            while len(ids) >= 2:
                best_rank = 1_000_000_000
                best_pair: tuple[int, int] | None = None
                best_new_id = -1
                for i in range(len(ids) - 1):
                    p = (ids[i], ids[i + 1])
                    info = ranks.get(p)
                    if info is not None and info[0] < best_rank:
                        best_rank, best_new_id = info
                        best_pair = p
                if best_pair is None:
                    break
                pa, pb = best_pair
                merged: list[int] = []
                i = 0
                n = len(ids)
                while i < n:
                    if i + 1 < n and ids[i] == pa and ids[i + 1] == pb:
                        merged.append(best_new_id)
                        i += 2
                    else:
                        merged.append(ids[i])
                        i += 1
                ids = merged

        res = tuple(ids)
        if len(self._chunk_cache) >= 8192:
            self._chunk_cache.clear()
        self._chunk_cache[raw_bytes] = res
        return res

    def encode(
        self,
        text: str,
        *,
        add_special: bool = False,
        parse_special: bool = True,
    ) -> list[int]:
        """Encode UTF-8 text (and optional `<|...|>` architecture tags) into token IDs."""
        s = str(text or "")
        out: list[int] = []
        if s:
            if parse_special:
                for seg in _SPECIAL_SPLIT_RE.split(s):
                    if not seg:
                        continue
                    sp_id = SPECIAL_TOKEN_TO_ID.get(seg)
                    if sp_id is not None:
                        out.append(sp_id)
                    else:
                        for piece in _PRETOKENIZE_RE.findall(seg):
                            out.extend(self._encode_chunk_bytes(piece.encode("utf-8")))
            else:
                for piece in _PRETOKENIZE_RE.findall(s):
                    out.extend(self._encode_chunk_bytes(piece.encode("utf-8")))

        if add_special:
            if not out or out[0] != BOS_ID:
                out.insert(0, BOS_ID)
            if out[-1] != EOS_ID:
                out.append(EOS_ID)
        return out

    def decode(self, token_ids: Sequence[int], *, skip_special: bool = False) -> str:
        """Decode token IDs back to UTF-8 text (`decode(encode(s, add_special=False)) == s`)."""
        parts: list[str] = []
        byte_buf = bytearray()
        tok_bytes = self._token_bytes
        max_valid = len(tok_bytes)

        for raw_tid in token_ids:
            tid = int(raw_tid)
            if 0 <= tid < BYTE_TOKEN_OFFSET:
                if byte_buf:
                    parts.append(byte_buf.decode("utf-8", errors="replace"))
                    byte_buf.clear()
                if not skip_special:
                    parts.append(ID_TO_SPECIAL_TOKEN[tid])
            elif BYTE_TOKEN_OFFSET <= tid < max_valid:
                byte_buf.extend(tok_bytes[tid])
            else:
                # Out-of-range random untrained token ID (> actual_vocab_size if merges < vocab_size - 266)
                # Map deterministically into safe printable byte or skip without crashing
                byte_buf.append(32 + (tid % 95))

        if byte_buf:
            parts.append(byte_buf.decode("utf-8", errors="replace"))
        return "".join(parts)

    def token_to_bytes(self, token_id: int) -> bytes:
        tid = int(token_id)
        if 0 <= tid < BYTE_TOKEN_OFFSET:
            return ID_TO_SPECIAL_TOKEN[tid].encode("utf-8")
        if BYTE_TOKEN_OFFSET <= tid < len(self._token_bytes):
            return self._token_bytes[tid]
        return bytes([32 + (tid % 95)])

    def chars_per_token(self, text_or_texts: str | Iterable[str]) -> float:
        """Compute average characters-per-token compression ratio on Russian/code text (excluding special tags)."""
        samples = [text_or_texts] if isinstance(text_or_texts, str) else list(text_or_texts)
        total_chars = 0
        total_tokens = 0
        for item in samples:
            s = str(item or "")
            if not s:
                continue
            # Strip special tokens so compression measures real language efficiency
            clean = _SPECIAL_SPLIT_RE.sub("", s)
            if not clean:
                continue
            ids = self.encode(clean, add_special=False, parse_special=False)
            total_chars += len(clean)
            total_tokens += len(ids)
        if total_tokens <= 0:
            return 0.0
        return round(float(total_chars) / float(total_tokens), 3)

    def sha256(self) -> str:
        payload = json.dumps(
            {
                "schema": TOKENIZER_SCHEMA,
                "vocab_size": self._target_vocab_size,
                "special_tokens": list(SPECIAL_TOKENS_V1),
                "merges": [[a, b] for a, b in self._merges],
            },
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": TOKENIZER_SCHEMA,
            "license": TOKENIZER_LICENSE,
            "vocab_size": self._target_vocab_size,
            "actual_vocab_size": self.actual_vocab_size,
            "byte_token_offset": BYTE_TOKEN_OFFSET,
            "special_tokens": list(SPECIAL_TOKENS_V1),
            "merges": [[a, b] for a, b in self._merges],
            "sha256": self.sha256(),
        }

    @classmethod
    def from_dict(cls, doc: dict[str, object]) -> "SkynetSeedTokenizerV1":
        if not isinstance(doc, dict):
            raise ValueError("tokenizer_doc_must_be_dict")
        if str(doc.get("schema") or "") != TOKENIZER_SCHEMA:
            raise ValueError(f"unsupported_tokenizer_schema: {doc.get('schema')!r}")
        sp = doc.get("special_tokens")
        if not isinstance(sp, list) or tuple(sp) != SPECIAL_TOKENS_V1:
            raise ValueError("special_tokens_mismatch")
        raw_merges = doc.get("merges")
        if not isinstance(raw_merges, list):
            raise ValueError("merges_must_be_list")
        merges_parsed: list[tuple[int, int]] = []
        for item in raw_merges:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                raise ValueError(f"invalid_merge_entry: {item!r}")
            merges_parsed.append((int(item[0]), int(item[1])))
        vs = int(doc.get("vocab_size") or max(LEGACY_STAGE0_VOCAB_SIZE, BASE_VOCAB_SIZE + len(merges_parsed)))
        return cls(merges_parsed, target_vocab_size=vs)

    def save(self, path: Path | str) -> Path:
        target = Path(path)
        _check_safe_file_target(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        _check_safe_file_target(target.parent)
        raw = (json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        _check_safe_file_target(tmp)
        try:
            tmp.write_bytes(raw)
            os.replace(tmp, target)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        return target

    @classmethod
    def load(cls, path: Path | str) -> "SkynetSeedTokenizerV1":
        target = Path(path)
        _check_safe_file_target(target)
        doc = json.loads(target.read_text(encoding="utf-8"))
        return cls.from_dict(doc)


class SeedStreamDecoderV1:
    """Incremental token-by-token UTF-8 & `<|intent|>` decoder for live `Skynet-Seed` streaming.

    Cleanly buffers incomplete trailing multi-byte UTF-8 sequences and separates
    `<|intent|>{category}<|/intent|><|assistant|>` from the visible Russian answer stream
    so raw XML/special tags NEVER leak into UI bubbles or TTS speech!
    """

    def __init__(self, tokenizer: SkynetSeedTokenizerV1, *, started_inside_intent: bool = True) -> None:
        self.tokenizer = tokenizer
        self._in_intent = bool(started_inside_intent)
        self._saw_assistant_tag = False
        self._intent_bytes = bytearray()
        self._visible_bytes = bytearray()
        self.predicted_intent: str = ""
        self._visible_emitted_any = False
        self._calc_hold_text: str = ""

    def _filter_calc_tags_incremental(self, chunk: str, *, final: bool = False) -> str:
        if not chunk and not self._calc_hold_text:
            return ""
        buf = self._calc_hold_text + chunk
        self._calc_hold_text = ""
        buf = _CALC_BLOCK_STRIP_RE.sub("", buf)
        if not final:
            open_idx = buf.find(CALC_OPEN_TOKEN)
            if open_idx >= 0:
                emit_part = buf[:open_idx]
                self._calc_hold_text = buf[open_idx:]
                if len(self._calc_hold_text) > 160:
                    # Malformed unclosed tag safety release
                    emit_part += self._calc_hold_text.replace(CALC_OPEN_TOKEN, "").replace(CALC_CLOSE_TOKEN, "")
                    self._calc_hold_text = ""
                return emit_part
            # Hold possible partial prefix of `<|calc|>` or `<|/calc|>` at end of chunk
            for tag in (CALC_OPEN_TOKEN, CALC_CLOSE_TOKEN):
                for plen in range(len(tag) - 1, 1, -1):
                    if buf.endswith(tag[:plen]):
                        self._calc_hold_text = buf[-plen:]
                        return buf[:-plen]
        return buf.replace(CALC_OPEN_TOKEN, "").replace(CALC_CLOSE_TOKEN, "")

    @staticmethod
    def _pop_complete_utf8(buf: bytearray) -> str:
        if not buf:
            return ""
        # Hold back 1..3 trailing bytes if they form an incomplete UTF-8 multi-byte sequence
        n = len(buf)
        hold = 0
        for back in range(1, min(4, n) + 1):
            b = buf[n - back]
            if (b & 0x80) == 0:
                # ASCII byte is complete
                hold = 0
                break
            if (b & 0xC0) == 0xC0:
                # Leading UTF-8 byte
                if (b & 0xE0) == 0xC0:
                    need = 2
                elif (b & 0xF0) == 0xE0:
                    need = 3
                elif (b & 0xF8) == 0xF0:
                    need = 4
                else:
                    need = 1
                hold = back if back < need else 0
                break
        emit_len = n - hold
        if emit_len <= 0:
            return ""
        chunk = bytes(buf[:emit_len]).decode("utf-8", errors="replace")
        del buf[:emit_len]
        return chunk

    def feed_token(self, token_id: int) -> tuple[str | None, str]:
        """Feed one generated token ID; returns `(newly_completed_intent_or_None, visible_text_delta)`."""
        tid = int(token_id)
        if tid in (PAD_ID, BOS_ID, EOS_ID, SYSTEM_ID, USER_ID):
            return (None, "")
        if tid == INTENT_OPEN_ID:
            if not self._saw_assistant_tag and not self.predicted_intent:
                self._in_intent = True
            return (None, "")
        if tid == INTENT_CLOSE_ID:
            if self._in_intent:
                self._in_intent = False
                raw_intent = bytes(self._intent_bytes).decode("utf-8", errors="replace").strip()
                self._intent_bytes.clear()
                self.predicted_intent = raw_intent
                return (raw_intent, "")
            return (None, "")
        if tid == ASSISTANT_ID:
            if self._in_intent:
                self._in_intent = False
                raw_intent = bytes(self._intent_bytes).decode("utf-8", errors="replace").strip()
                self._intent_bytes.clear()
                if raw_intent and not self.predicted_intent:
                    self.predicted_intent = raw_intent
                    self._saw_assistant_tag = True
                    return (raw_intent, "")
            self._saw_assistant_tag = True
            return (None, "")
        if tid == CODE_OPEN_ID:
            self._visible_bytes.extend(b"\n```python\n")
            return (None, self._pop_complete_utf8(self._visible_bytes))
        if tid == CODE_CLOSE_ID:
            self._visible_bytes.extend(b"\n```\n")
            return (None, self._pop_complete_utf8(self._visible_bytes))

        raw_b = self.tokenizer.token_to_bytes(tid)
        if self._in_intent:
            self._intent_bytes.extend(raw_b)
            # Safety guard: if an untrained random Step-0 model never emits `<|/intent|>`,
            # stop buffering intent after 64 bytes and treat subsequent bytes as visible babble.
            if len(self._intent_bytes) > 64:
                self._in_intent = False
                self._visible_bytes.extend(self._intent_bytes)
                self._intent_bytes.clear()
                delta = self._pop_complete_utf8(self._visible_bytes)
                return (None, delta)
            return (None, "")

        self._visible_bytes.extend(raw_b)
        delta = self._filter_calc_tags_incremental(self._pop_complete_utf8(self._visible_bytes), final=False)
        if not self._visible_emitted_any and delta:
            delta = delta.lstrip()
            if delta:
                self._visible_emitted_any = True
        return (None, delta)

    def flush(self) -> str:
        if self._in_intent and self._intent_bytes:
            # Untrained model ended before closing `<|/intent|>` -> surface raw babble honestly
            self._visible_bytes.extend(self._intent_bytes)
            self._intent_bytes.clear()
            self._in_intent = False
        rem_utf8 = ""
        if self._visible_bytes:
            rem_utf8 = bytes(self._visible_bytes).decode("utf-8", errors="replace")
            self._visible_bytes.clear()
        rem = self._filter_calc_tags_incremental(rem_utf8, final=True)
        if not rem:
            return ""
        if not self._visible_emitted_any:
            rem = rem.lstrip()
        return rem
