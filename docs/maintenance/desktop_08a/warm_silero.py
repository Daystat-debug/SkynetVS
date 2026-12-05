"""Separate resident-model CPU trial. Measures synthesis only, with no player."""
import hashlib
import json
from pathlib import Path
import socket
import statistics
import sys
import time

from silero_worker import MODEL_SHA256, deny_network


def run(weights):
    socket.socket.connect = socket.socket.connect_ex = deny_network
    start = time.perf_counter()
    import torch
    import psutil
    with weights.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == MODEL_SHA256
    torch.set_num_threads(4)
    model = torch.package.PackageImporter(str(weights)).load_pickle("tts_models", "model")
    loaded = time.perf_counter()
    rows = []
    phrases = ("Привет. На связи.", "Напомню через двадцать минут проверить микрофон.",
               "В списке 12 напоминаний. Следующее — в 18:45. Показать остальные?")
    with torch.inference_mode():
        for rep in range(2):
            for i, phrase in enumerate(phrases):
                t = time.perf_counter()
                cpu = time.process_time()
                pcm = model.apply_tts(text=phrase, speaker="xenia", sample_rate=48000)
                rows.append(dict(repeat=rep+1, phrase=i+1, synthesis_s=round(time.perf_counter()-t,3),
                                 cpu_s=round(time.process_time()-cpu,3), duration_s=round(pcm.numel()/48000,3)))
    return dict(import_verify_load_s=round(loaded-start,3), rows=rows,
                peak_mib=round(psutil.Process().memory_info().peak_wset/2**20,1),
                median_s=statistics.median(r["synthesis_s"] for r in rows))


if __name__ == "__main__":
    weights, out = map(Path, sys.argv[1:])
    out.write_text(json.dumps(run(weights), indent=2)+"\n","utf8")
