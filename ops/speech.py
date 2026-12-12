"""Optional trusted lab transcriber. Input is PCM WAV bytes, output is one suggestion."""
import sys
import json
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from skynet.main import offline
from skynet.profile import check
from skynet.voice import pcm

PIN = "30ff51459d0d48c54e9016777c6b4cc2276bd9bfa08f48adf6e2cfca9acf07c1"


def main():
    sys.addaudithook(offline)
    start = perf_counter_ns()
    frames = pcm(sys.stdin.buffer.read(400001))
    path = Path(sys.argv[1]).resolve(strict=True)
    check(path.is_relative_to(Path("D:/SkynetVS-Lab").resolve(strict=True)),"lab_model")
    files = {f.relative_to(path).as_posix():sha256(f.read_bytes()).hexdigest()
             for f in path.rglob("*") if f.is_file()}
    check(sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()==PIN,"model")
    import vosk
    vosk.SetLogLevel(-1)
    recognizer = vosk.KaldiRecognizer(vosk.Model(str(path)),16000)
    ready = perf_counter_ns()
    result = []
    for i in range(0,len(frames),3200):
        if recognizer.AcceptWaveform(frames[i:i+3200]):
            result.append(json.loads(recognizer.Result())["text"])
    result.append(json.loads(recognizer.FinalResult())["text"])
    text = " ".join(x for x in result if x)
    check(len(text)<=256,"oversize")
    print(json.dumps(dict(schema=1,text=text,cold=ready-start,decode=perf_counter_ns()-ready)))


if __name__=="__main__":
    main()
