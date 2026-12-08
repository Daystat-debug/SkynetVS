"""Generate and replay A/R/O requests. This module reads only public episode material."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import random
import sys
import time
from urllib.error import URLError

sys.path.insert(0,str(Path(__file__).resolve().parent))
from run_core47 import session
from core47_fragments import compact, digest

DIR=Path(__file__).resolve().parents[1]/"docs/maintenance/core_49"
MODELS=("qwen","nemotron")
BUDGET=1024
SYSTEM="""Объясни по-русски поведение указанной чистой функции Python применительно к заданному вопросу. Кратко назови существенные условия, границы и порядок выбора. Спрогнозируй результат для каждого из трёх новых вызовов. Верни один JSON-объект ровно с полями explanation (текст), predictions (объект с ключами x,y,z и самими значениями), status (complete, partial или insufficient). Значения возвращай как JSON: None это null, кортеж это массив, исключение это объект {"exception":"ИмяТипа"}. Не вкладывай нормальный результат в дополнительный объект. Отмечай complete, только если объяснение и все прогнозы считаешь полными."""
REVISION="Пересмотри собственный первоначальный ответ. Проверь объяснение и прогноз каждого вызова. Снова верни самостоятельный итог в том же формате."

def public():
    def read(name):
        return json.loads((DIR/(name+".json")).read_text(encoding="utf-8"))
    return read("cases"),read("sources"),read("observations")

def question(c,s):
    return f"Функция {c['function']} из {s['path']}. Полный код с зависимостями:\n{s['code']}\nВопрос: {c['question']}\nПроверочные вызовы (именованные аргументы): "+compact(c["tests"])

def request(c,s,obs,mode,initial):
    messages=[dict(role="system",content=SYSTEM),dict(role="user",content=question(c,s))]
    if mode!="A":
        messages.append(dict(role="assistant",content=initial))
        text=REVISION
        if mode=="O":
            text+="\nПодлинные наблюдения (аргументы, результат): "+compact(obs)
        messages.append(dict(role="user",content=text))
    return dict(messages=messages,temperature=0,seed=49,max_tokens=BUDGET,cache_prompt=False,
                chat_template_kwargs={"enable_thinking":False},response_format={"type":"json_object"})

def members(cases,panel):
    return sorted(k for k in cases if k.startswith("D" if panel=="debug" else "P"))

def run(stand,model,panel):
    cases,sources,obs=public()
    ids=members(cases,panel)
    rng=random.Random(49)
    rng.shuffle(ids)
    folder=stand/"runs"/(panel+"-"+model)
    folder.mkdir()
    with session(stand,model,False,folder) as http,(folder/"rows.jsonl").open("x",encoding="utf-8") as f:
        props=http("/props")
        meta={k:props.get(k) for k in ("build_info","chat_template","total_slots")}
        assert meta["chat_template"],"missing native chat template"
        (folder/"template.json").write_text(compact(meta),encoding="utf-8")
        for idx,k in enumerate(ids):
            c=cases[k]
            first=None
            branches=("R","O") if idx%2==0 else ("O","R")
            for mode in ("A",*branches):
                if mode!="A" and first is None:
                    row=dict(id=k,mode=mode,technical="initial_unavailable")
                else:
                    req=request(c,sources[c["function"]],obs[k],mode,first)
                    start=time.time()
                    row=dict(id=k,mode=mode,request=req,sha256=digest(req),start=start)
                    try:
                        response=http("/v1/chat/completions",req,timeout=600 if panel=="control" else 120)
                    except (URLError,TimeoutError,ConnectionError) as err:
                        row.update(technical=type(err).__name__,end=time.time())
                    else:
                        choice=response["choices"][0]
                        message=choice["message"]
                        row.update(end=time.time(),output=message.get("content") or "",finish=choice["finish_reason"],
                                   usage=response["usage"],reasoning_chars=len(message.get("reasoning_content") or ""),
                                   model_id=response.get("model"))
                        if mode=="A":
                            first=row["output"]
                f.write(compact(row)+"\n")
                f.flush()

def archive(stand,panel,verify):
    cases,sources,obs=public()
    dest=DIR/(panel+"-raw.json.gz")
    data=json.loads(gzip.decompress(dest.read_bytes())) if verify else {}
    ids=members(cases,panel)
    for model in MODELS:
        if not verify:
            folder=stand/"runs"/(panel+"-"+model)
            load=lambda name:[json.loads(s) for s in (folder/name).read_text(encoding="utf-8").splitlines()]
            data[model]=dict(rows=load("rows.jsonl"),resources=load("memory.jsonl"),
                             template=json.loads((folder/"template.json").read_text(encoding="utf-8")))
        rows=data[model]["rows"]
        index={(r["id"],r["mode"]):r for r in rows}
        assert len(index)==len(rows)==len(ids)*3
        for k in ids:
            c=cases[k]
            initial=index[k,"A"].get("output")
            for mode in ("A","R","O"):
                row=index[k,mode]
                if mode!="A" and initial is None:
                    assert row["technical"]=="initial_unavailable"
                    continue
                req=request(c,sources[c["function"]],obs[k],mode,initial)
                assert req==row["request"] and digest(req)==row["sha256"]
            if initial is not None:
                r=index[k,"R"]["request"];o=index[k,"O"]["request"]
                assert r["messages"][:-1]==o["messages"][:-1]
                assert o["messages"][-1]["content"]==r["messages"][-1]["content"]+"\nПодлинные наблюдения (аргументы, результат): "+compact(obs[k])
    if not verify:
        with dest.open("xb") as f:
            f.write(gzip.compress(compact(data).encode(),mtime=0))

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stand",type=Path)
    cli.add_argument("action",choices=(*MODELS,"record","verify"))
    cli.add_argument("panel",choices=("debug","control"))
    a=cli.parse_args()
    if a.action in MODELS:
        run(a.stand.resolve(),a.action,a.panel)
    else:
        archive(a.stand,a.panel,a.action=="verify")
