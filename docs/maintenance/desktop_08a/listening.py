"""Create local, level-matched WAVs from successful runs. Failed partial streams are excluded."""
import argparse
import hashlib
import html
import json
from pathlib import Path
import wave

import av
import numpy as np

VOICES = {
    "A": ("eugene", "Silero · Eugene", "мужской"),
    "B": ("irina", "Piper · Irina", "женский"),
    "C": ("piper", "Piper · Ruslan", "мужской"),
    "D": ("edge", "Edge · SvetlanaNeural", "женский"),
    "E": ("baya", "Silero · Baya", "женский"),
    "F": ("aidar", "Silero · Aidar", "мужской"),
    "G": ("silero", "Silero · Xenia", "женский"),
    "H": ("sapi", "Windows SAPI · Microsoft Irina Desktop", "женский"),
}
PHRASES = ["Привет. На связи.", "Напомню через двадцать минут проверить микрофон.",
           "В списке 12 напоминаний. Следующее — в 18:45. Показать остальные?"]


def decode(path):
    blocks = []
    with av.open(str(path)) as src:
        resampler = av.AudioResampler(format="flt", layout="mono", rate=48000)
        for frame in src.decode(audio=0):
            blocks.extend(f.to_ndarray().ravel() for f in resampler.resample(frame))
        blocks.extend(f.to_ndarray().ravel() for f in resampler.resample(None))
    audio = np.concatenate(blocks)
    # Equalize RMS over active 20 ms frames, keeping pauses and dynamics.
    frames = audio[:audio.size // 960 * 960].reshape(-1, 960)
    power = (frames**2).mean(axis=1)
    active = power > power.max() * .001
    gain = min(.10 / np.sqrt(power[active].mean()), .95 / np.abs(audio).max())
    return np.round(audio * gain * 32767).astype("<i2")


def save(path, pcm):
    with wave.open(str(path), "wb") as w:
        w.setparams((1,2,48000,0,"NONE","not compressed"))
        w.writeframes(pcm.tobytes())


def create(root, dest):
    dest.mkdir(parents=True, exist_ok=True)
    inputs = {}
    manifest = []
    for folder in ("final", "others", "supplement"):
        directory = root / folder
        results = directory / "measurements.json"
        if not results.exists():
            continue
        for row in json.loads(results.read_bytes()):
            if row["synthesis"]["code"] or not row.get("sample_sha256"):
                continue
            key, i, rep = row["engine"], row["phrase"], row["repeat"]
            ext = "mp3" if key=="edge" else "wav"
            f = directory / f"{key}-{i}-{rep}.{ext}"
            assert hashlib.sha256(f.read_bytes()).hexdigest() == row["sample_sha256"]
            inputs.setdefault((key,i),f)
    for i in range(1,4):
        inputs["sapi",i] = root / "samples" / f"sapi-{i}.wav"
    cards = []
    for code,(key,name,gender) in VOICES.items():
        clips = []
        cells = []
        for i in range(1,4):
            path = inputs.get((key,i))
            if path is None:
                cells.append("<td>Нет завершённой записи</td>")
                continue
            pcm = decode(path)
            tag = f"{code}-{i}.wav"
            save(dest/tag, pcm)
            manifest.append(dict(code=code, voice=name, phrase=i, seconds=round(pcm.size/48000,3),
                                 source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                                 wav_sha256=hashlib.sha256((dest/tag).read_bytes()).hexdigest()))
            clips.extend((pcm,np.zeros(19200,dtype="<i2")))
            cells.append(f'<td><audio controls preload="none" src="{tag}"></audio></td>')
        if clips:
            save(dest/f"{code}.wav",np.concatenate(clips[:-1]))
        cards.append(f"<tr><th>{code} · {gender}</th>{''.join(cells)}</tr>")
    key = " &nbsp; · &nbsp; ".join(code+" — "+name for code,(_,name,_) in VOICES.items())
    page = f"""<!doctype html><html lang="ru"><meta charset="utf-8"><title>SkynetVS · Прослушивание</title>
<style>body{{font:17px/1.5 system-ui;margin:4vw;color:#182735;background:#f7f8fa}}main{{max-width:1200px;margin:auto}}table{{border-collapse:collapse;width:100%}}td,th{{text-align:left;padding:.6em;border-bottom:1px solid #ccd5dc}}audio{{width:100%;min-width:125px}}details{{margin:1em 0}}h1{{line-height:1.15}}</style>
<main><h1>Какой голос подходит SkynetVS?</h1><p>Слушайте по столбцам. Для каждого голоса оцените естественность, ударения и утомляемость от 1 до 5. В третьей фразе проверьте число и время. Выберите по одному мужскому и женскому финалисту.</p>
<ol>{''.join('<li>'+html.escape(t)+'</li>' for t in PHRASES)}</ol>
<table><thead><tr><th>Голос</th><th>Приветствие</th><th>Напоминание</th><th>Числа и вопрос</th></tr></thead><tbody>{''.join(cards)}</tbody></table>
<details><summary>Показать названия голосов</summary><p>{key}</p></details>
<p>Примеры воспроизводятся с диска. Громкость сравнительных записей выровнена, темп сохранён.</p></main></html>"""
    (dest/"index.html").write_text(page,"utf8")
    (dest/"samples.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n","utf8")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("work",type=Path)
    p.add_argument("destination",type=Path)
    a=p.parse_args()
    create(a.work,a.destination)
