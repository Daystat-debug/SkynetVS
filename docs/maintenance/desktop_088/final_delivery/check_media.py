"""Decode both saved files to EOF and measure the test tone and neutral screen."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np

capture, tools, output = map(Path, sys.argv[1:])
report = []
files = sorted(capture.iterdir())
assert sorted(p.suffix for p in files) == [".m4a", ".mp4"]


def decode(path, *args):
    return subprocess.check_output([tools / "ffmpeg.exe", "-nostdin", "-xerror", "-v", "error",
                                    "-i", path, *args, "-"])


for path in files:
    info = json.loads(subprocess.check_output([tools / "ffprobe.exe", "-v", "error", "-show_entries",
        "stream=codec_name,codec_type,width,height,sample_rate,channels:format=duration,size",
        "-of", "json", path]))
    audio = np.frombuffer(decode(path, "-map", "0:a", "-ac", "1", "-ar", "16000", "-f", "f32le"), dtype="<f4")
    assert len(audio) > 16000 and np.all(np.isfinite(audio))
    blocks = audio[:len(audio)//8000*8000].reshape(-1,8000)
    spectrum = np.abs(np.fft.rfft(blocks*np.hanning(8000),axis=1))
    # Half-second windows give 2 Hz resolution.
    tone_dbfs = 20*np.log10(max(1e-12,float(np.max(spectrum[:,220]))*4/8000))
    assert tone_dbfs > -65, (path, tone_dbfs)
    row = dict(file=path.name, bytes=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
               probe=info, decoded_audio_seconds=len(audio)/16000, peak_440Hz_dbfs=round(tone_dbfs,2))
    codecs=[s["codec_name"] for s in info["streams"]]
    if path.suffix==".mp4":
        assert sorted(codecs)==["aac","h264"]
        pixels=decode(path,"-map","0:v","-vf","scale=32:18",
                      "-vsync","0","-pix_fmt","rgb24","-f","rawvideo")
        rgb=np.frombuffer(pixels,dtype=np.uint8).reshape(-1,18,32,3).astype(int)
        # A visible recording indicator may cover the center; check the scene
        # across the frame. Require a majority in each matching frame.
        coverage=(abs(rgb-[32,64,96]).max(axis=3)<=10).mean(axis=(1,2))
        matches=int((coverage>0.5).sum())
        assert len(rgb)>1 and matches>len(rgb)/2
        row.update(decoded_frames=len(rgb), neutral_scene_frames=matches)
    else:
        assert codecs==["aac"]
    report.append(row)
output.write_text(json.dumps(report,indent=2,ensure_ascii=False),"utf8")
