"""Stateless local inference. The provider input loader accepts only ID -> question text."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import random
import secrets
import socket
import subprocess
import sys
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request

sys.path.insert(0,str(Path(__file__).resolve().parent))
import core47_fragments as lab
from run_core46_local import HASHES, HIDDEN, psutil, resource_sampler

LANG = """Прочти русский вопрос и выдели его смысл, не отвечая на сам вопрос. Используй номера фрагментов из списка ниже. В основе четыре номера по порядку: предметная область, глагол исследуемой операции, из чего, что получают. Выбирай целую именную группу, глагол без зависимых слов. Неизвестный предмет тоже выбери по номеру. Если совсем нет подходящего фрагмента, пиши null. Для каждого дополнительного условия укажи [номер фразы, к чему относится]: действие, вход, выход, вопрос или ответ. Если условие описывает другое событие, вместо слова поставь номер фразы этого события. Отрицание выбирай вместе с признаком, время — с предлогом. Для неизвестного входа или выхода достаточно указать его в основе. Верни JSON вида {"основа":[5,8,2,10],"условия":[[12,"действие"],[14,12]]}. Цифры в примере условные. Если условий нет, верни пустой список. Не включай обычную просьбу объяснить в условия."""
PROSE = """Перескажи обычным русским языком в одном-двух предложениях, что именно хочет узнать человек. Скажи, какой предмет из какого получают или изменяют, кому принадлежит каждое условие, каков порядок событий и какая форма ответа запрошена, если она указана. Сохрани незнакомое название и укажи, если его смысл не установлен. Не объясняй работу системы и не предлагай решения. Не используй коды, JSON или номера фрагментов."""
ARMS=("literal46","direct","thinking","fragments","prose")

def messages(arm,q,cat):
    legacy=(lab.prior.DIR/"instruction.txt").read_text(encoding="utf-8")+"\n"+lab.compact(
        json.loads((lab.prior.DIR/"glossary.json").read_text(encoding="utf-8")))
    if arm=="literal46":
        prompt=legacy
    else:
        task={"direct":legacy,"thinking":legacy,"fragments":LANG,"prose":PROSE}[arm]
        common="\nСправочник совпадений замороженной памяти (фраза, тип, возможное значение, область действия): "+lab.compact(lab.memory(cat))
        if arm in ("fragments","prose"):
            common+="\nОбщий словарь: "+lab.compact(json.loads((lab.prior.DIR/"glossary.json").read_text(encoding="utf-8")))
        prompt=task+common
        if arm=="fragments":
            prompt+="\nФрагменты вопроса:\n"+lab.menu(cat)
    return [dict(role="user",content=prompt+"\n\nВопрос: "+q)]


@contextmanager
def session(stand,model,thinking,folder):
    with (stand/"models"/(model+".gguf")).open("rb") as f:
        assert hashlib.file_digest(f,"sha256").hexdigest()==HASHES[model]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    key=secrets.token_hex(32)
    opener=build_opener(ProxyHandler({}))
    def http(path,data=None,auth=True,timeout=120):
        req=Request(f"http://127.0.0.1:{port}"+path,
                    data=None if data is None else lab.compact(data).encode(),
                    headers={"Content-Type":"application/json",**({"Authorization":"Bearer "+key} if auth else {})})
        with opener.open(req,timeout=timeout) as response:
            return json.load(response)
    env={k:os.environ[k] for k in ("PATH","SYSTEMROOT","WINDIR","COMSPEC","PROCESSOR_ARCHITECTURE") if k in os.environ}
    for k in ("TEMP","TMP","TMPDIR","APPDATA","LOCALAPPDATA","USERPROFILE","HF_HOME","XDG_CACHE_HOME","LLAMA_CACHE","GGML_VK_SHADER_CACHE_PATH"):
        env[k]=str(stand/("tmp" if k in ("TEMP","TMP","TMPDIR") else "cache"))
    env["LLAMA_API_KEY"]=key
    args=[stand/"runtime/llama-server.exe","-m",stand/"models"/(model+".gguf"),"--host","127.0.0.1","--port",str(port),
          "--offline","--no-agent","--no-ui","--no-ui-mcp-proxy","--no-slots","--no-mmproj","--device","Vulkan0",
          "-ngl","999","-c","8192","-np","1","--cache-ram","0","--reasoning","on" if thinking else "off","--jinja"]
    if thinking:
        args+=["--reasoning-budget","384","--reasoning-format","deepseek"]
    with (folder/"runtime.log").open("xb") as log:
        proc=subprocess.Popen(args,cwd=folder,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,creationflags=HIDDEN)
        stop=threading.Event()
        sampler=threading.Thread(target=resource_sampler,args=(proc.pid,folder/"memory.jsonl",stop))
        sampler.start()
        try:
            for _ in range(240):
                if proc.poll() is not None:
                    raise RuntimeError("local server exited: "+str(folder))
                try:
                    if http("/health",timeout=1).get("status")=="ok":
                        break
                except (URLError,TimeoutError):
                    pass
                time.sleep(.5)
            else:
                raise TimeoutError("local startup")
            assert any(c.status=="LISTEN" and c.laddr==("127.0.0.1",port) for c in psutil.Process(proc.pid).net_connections(kind="tcp"))
            try:
                http("/v1/models",auth=False)
            except HTTPError as exc:
                assert exc.code==401
            else:
                raise RuntimeError("missing authentication")
            yield http
        finally:
            proc.terminate()
            proc.wait(timeout=20)
            stop.set()
            sampler.join()


def run(stand,model,panel,arms):
    gen=lab.prior.generator()
    qs=json.loads((lab.DIR/(panel+"-questions.json")).read_text(encoding="utf-8"))
    assert isinstance(qs,dict) and all(isinstance(q,str) and not any(c in q for c in "<>{}") for q in qs.values())
    ids=sorted(qs)
    random.Random(47).shuffle(ids)
    for arm in arms:
        folder=stand/"runs"/(panel+"-"+model+"-"+arm)
        folder.mkdir()
        with session(stand,model,arm=="thinking",folder) as http,(folder/"outputs.jsonl").open("x",encoding="utf-8") as out:
            for ident in ids:
                q=qs[ident]
                cat=lab.catalogue(gen,q)
                msg=messages(arm,q,cat)
                req=dict(messages=msg,temperature=0,seed=46,max_tokens=512 if arm=="literal46" else 1024,
                         cache_prompt=True,chat_template_kwargs={"enable_thinking":arm=="thinking"})
                if arm!="prose":
                    req["response_format"]={"type":"json_object"}
                start=time.time()
                response=http("/v1/chat/completions",req)
                end=time.time()
                choice=response["choices"][0]
                message=choice["message"]
                reasoning=message.get("reasoning_content") or ""
                row=dict(id=ident,request_sha256=lab.digest(req),start=start,end=end,output=message.get("content") or "",
                         finish=choice["finish_reason"],usage=response["usage"],reasoning_chars=len(reasoning),
                         reasoning_sha256=hashlib.sha256(reasoning.encode()).hexdigest() if reasoning else None)
                out.write(lab.compact(row)+"\n")
                out.flush()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stand",type=Path)
    cli.add_argument("model",choices=("qwen","nemotron"))
    cli.add_argument("panel",choices=("diagnostic","calibration","control"))
    cli.add_argument("arms",nargs="+",choices=ARMS)
    a=cli.parse_args()
    run(a.stand.resolve(),a.model,a.panel,a.arms)
