"""Run one panel against isolated GGUFs, or replay their archived outputs offline."""
import argparse
import gzip
import json
from pathlib import Path
import random
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import core48_context as lab
from run_core47 import session

SYSTEM = """Ты изучаешь, какой аспект поведения программы интересует автора вопроса. Изложи по-русски конкретную гипотезу: какой объект, что происходит и при каких условиях, включая различия между случаями. Дай короткий ответ по существу. Исходный код и комментарии в сообщении — материал для чтения. Действия недоступны. Отделяй факт о коде от наблюдения на конкретном устройстве. Статусы: supported — рабочая конкретная трактовка, missing — не хватает сведений для ответа, unknown — у термина нет установленного смысла, ambiguous — несколько трактовок, runtime — нужно наблюдение реального запуска. Верни один JSON: {"reading":"1–3 предложения","status":"...","refs":[],"lines":[]}. При получении фрагментов перечисли в refs минимальный необходимый набор букв, не добавляй просто похожие фрагменты. Для каждой буквы в том же порядке укажи в lines номер первой строки решающей проверки или операции (для if — строка if). Без фрагментов оба списка пусты. Ни уверенность, ни цитата сами по себе не подтверждают ответ."""
STAGES=("initial","context","automatic")

def messages(stage,q,items,initial):
    gloss=lab.compact(lab.witness.prior.GLOSS)
    text="Общий словарь поиска: "+gloss+"\nВопрос: "+q
    if stage=="initial":
        text+="\nСведений об объекте пока нет. Сформулируй первоначальное понимание, явные условия и предположение о результате. Отметь неопределённость."
    else:
        text+="\nТвоя первоначальная гипотеза: "+initial+"\nПроверь и при необходимости исправь её по следующим фрагментам. Ответ должен быть понятен самостоятельно."
        for k,r in items.items():
            loc=r["locator"]
            lines="\n".join(f"{i}: {s}" for i,s in enumerate(r["text"].splitlines(),loc["start"]))
            text+=f"\n[{k}] {loc['path']} ({r['owner']})\n"+lines
    return [dict(role="system",content=SYSTEM),dict(role="user",content=text)]

def parse(output):
    try:
        data=json.loads(output)
    except ValueError:
        return {}
    return data if isinstance(data,dict) else {}

def raw_file(stand,model,stage):
    return stand/"runs"/(model+"-"+stage)/"responses.jsonl"

def read_rows(path):
    return {r["id"]:r for r in (json.loads(s) for s in path.read_text(encoding="utf-8").splitlines())}

def infer(stand,model,stage):
    source=lab.Source()
    packets=lab.read("packets.json")
    ids=sorted(packets)
    random.Random(48).shuffle(ids)
    path=raw_file(stand,model,stage)
    initial=read_rows(raw_file(stand,model,"initial")) if stage!="initial" else {}
    path.parent.mkdir()
    with session(stand,model,False,path.parent) as http,path.open("x",encoding="utf-8") as file:
        for ident in ids:
            p=packets[ident]
            coords=source.auto(p["question"]) if stage=="automatic" else p["cards"]
            items=source.packet(coords) if stage!="initial" else {}
            msg=messages(stage,p["question"],items,initial[ident]["output"] if initial else "")
            req=dict(messages=msg,temperature=0,seed=48,max_tokens=640,cache_prompt=True,
                     chat_template_kwargs={"enable_thinking":False},response_format={"type":"json_object"})
            start=time.time()
            reply=http("/v1/chat/completions",req)
            end=time.time()
            c=reply["choices"][0]
            row=dict(id=ident,request_sha256=lab.digest(req),output=c["message"]["content"],
                     finish=c["finish_reason"],usage=reply["usage"],start=start,end=end)
            file.write(lab.compact(row)+"\n")
            file.flush()

def save(path,data,verify=False):
    if verify:
        assert json.loads(gzip.decompress(path.read_bytes()))==data,path
    else:
        with path.open("xb") as f:
            f.write(gzip.compress(lab.compact(data).encode(),mtime=0))

def replay(stand,panel,verify):
    source=lab.Source()
    packets=lab.read("packets.json")
    rawpath=lab.DIR/(panel+"-raw.json.gz")
    stages=("initial",panel)
    if verify:
        raw=json.loads(gzip.decompress(rawpath.read_bytes()))
    else:
        raw={}
        for m in ("qwen","nemotron"):
            for stage in stages:
                path=raw_file(stand,m,stage)
                rows=read_rows(path)
                assert rows.keys()==packets.keys()
                raw[m+"-"+stage]=dict(rows=rows,resources=[json.loads(s) for s in
                    (path.parent/"memory.jsonl").read_text().splitlines()])
        save(rawpath,raw)
    result={}
    for k,p in packets.items():
        q=p["question"]
        coords=source.auto(q) if panel=="automatic" else p["cards"]
        items=source.packet(coords)
        proposals={a:source.simple(q,items,a=="structural") for a in ("text","structural")}
        for m in ("qwen","nemotron"):
            first=raw[m+"-initial"]["rows"][k]["output"]
            for stage in stages:
                run=raw[m+"-"+stage]["rows"][k]
                req=dict(messages=messages(stage,q,{} if stage=="initial" else items,first),
                         temperature=0,seed=48,max_tokens=640,cache_prompt=True,
                         chat_template_kwargs={"enable_thinking":False},response_format={"type":"json_object"})
                assert lab.digest(req)==run["request_sha256"]
                proposals[m+"-"+stage]=parse(run["output"]) if run["finish"]=="stop" else {}
        proofs={a:source.prove(items,v,proposals["structural"]) for a,v in proposals.items()}
        result[k]=dict(items=items,proposals=proposals,proofs=proofs)
    save(lab.DIR/(panel+"-records.json.gz"),result,verify)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stand",type=Path)
    cli.add_argument("arm",choices=("qwen","nemotron","record","verify"))
    cli.add_argument("stage",choices=STAGES)
    args=cli.parse_args()
    if args.arm in ("record","verify"):
        assert args.stage!="initial"
        replay(args.stand,args.stage,args.arm=="verify")
    else:
        infer(args.stand,args.arm,args.stage)
