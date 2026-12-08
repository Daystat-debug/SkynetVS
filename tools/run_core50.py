"""Run one-shot predictions on a local, offline llama.cpp server and archive the wire data."""
import argparse
from contextlib import contextmanager
import gzip
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_core46_local import HIDDEN, psutil, resource_sampler

DIR = Path(__file__).resolve().parents[1] / "docs/maintenance/core_50"
OLD = DIR.parent / "core_49"
ORDER = ("qwen-off", "qwen-on", "nemotron-off", "nemotron-on")
INSTRUCTION = ('Предскажи результаты трёх вызовов указанной функции Python. Верни только JSON-объект '
               'с ключами x, y, z и результатом каждого вызова. Передавай None как null, кортеж или список '
               'как массив, исключение как {"exception":"ИмяТипа"}. Сохраняй типы значений.')
SMOKE = {
    "T1": ("increment", "def increment(n):\n    return n + 1\n", {"x":{"n":1},"y":{"n":3},"z":{"n":0}}),
    "T2": ("tail", "def tail(word):\n    return word[-1:]\n", {"x":{"word":"АБ"},"y":{"word":""},"z":{"word":"сад"}}),
}


def wire(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def material(panel):
    if panel == "smoke":
        return SMOKE
    sources = json.loads((OLD / "sources.json").read_bytes())
    cases = json.loads((OLD / "cases.json").read_bytes())
    return {k: (v["function"], sources[v["function"]]["code"], v["tests"])
            for k, v in sorted(cases.items()) if k.startswith("P")}


def request(profile, case):
    model, mode = profile.split("-")
    thinking = mode == "on"
    name, code, tests = case
    prompt = f"{INSTRUCTION}\n\n{code}\nФункция {name}. Именованные аргументы вызовов:\n{wire(tests)}"
    if model == "qwen":
        params = dict(temperature=0.6 if thinking else 0.7, top_p=0.95 if thinking else 0.8,
                      top_k=20, min_p=0.0, presence_penalty=1.5)
    else:
        params = dict(temperature=1.0, top_p=0.95, top_k=0, min_p=0.0, presence_penalty=0.0)
    return dict(messages=[dict(role="user",content=prompt)], **params, seed=50, max_tokens=4096,
                repeat_penalty=1.0, frequency_penalty=0.0, cache_prompt=False,
                chat_template_kwargs={"enable_thinking": thinking})


@contextmanager
def session(stand, profile, folder):
    model, mode = profile.split("-")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    key = secrets.token_hex(32)
    opener = build_opener(ProxyHandler({}))
    def http(endpoint, body=None, timeout=5):
        req = Request(f"http://127.0.0.1:{port}"+endpoint, data=None if body is None else body.encode(),
                      headers={"Authorization":"Bearer "+key, "Content-Type":"application/json"})
        with opener.open(req, timeout=timeout) as response:
            return response.read().decode("utf-8")

    env = {k:os.environ[k] for k in ("PATH","SYSTEMROOT","WINDIR","COMSPEC","PROCESSOR_ARCHITECTURE") if k in os.environ}
    for k in ("TEMP","TMP","TMPDIR","APPDATA","LOCALAPPDATA","USERPROFILE","HF_HOME","XDG_CACHE_HOME","LLAMA_CACHE","GGML_VK_SHADER_CACHE_PATH"):
        env[k] = str(stand / ("tmp" if k in ("TEMP","TMP","TMPDIR") else "cache"))
    env["LLAMA_API_KEY"] = key
    args = [str(stand/"runtime/llama-server.exe"), "-m", str(stand/"models"/(model+".gguf")),
            "--host","127.0.0.1","--port",str(port),"--offline","--no-agent","--no-ui","--no-ui-mcp-proxy",
            "--no-slots","--no-mmproj","--device","Vulkan0","-ngl","999","-c","8192","-np","1","--cache-ram","0",
            "--no-context-shift","--jinja","--reasoning",mode,"--reasoning-format","deepseek","--reasoning-budget","-1"]
    with (folder/"runtime.log").open("xb") as log:
        proc = subprocess.Popen(args, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=HIDDEN)
        stop = threading.Event()
        sampler = threading.Thread(target=resource_sampler, args=(proc.pid, folder/"resources.jsonl", stop))
        sampler.start()
        try:
            for _ in range(360):
                if proc.poll() is not None:
                    raise RuntimeError(f"server exited {proc.returncode}")
                try:
                    if json.loads(http("/health",timeout=1)).get("status") == "ok":
                        break
                except (URLError, TimeoutError):
                    pass
                time.sleep(0.5)
            else:
                raise TimeoutError("startup")
            yield http, args
        finally:
            proc.terminate()
            proc.wait(timeout=30)
            stop.set()
            sampler.join()


def run(stand, panel, profile):
    folder = stand/"runs"/(panel+"-"+profile)
    folder.mkdir()
    with session(stand, profile, folder) as (http, args):
        props = json.loads(http("/props"))
        meta = {"argv":args,"template":props["chat_template"],"defaults":props["default_generation_settings"],
                "build_info":props.get("build_info"),"free_ram":psutil.virtual_memory().available}
        (folder/"meta.json").write_text(wire(meta), encoding="utf-8")
        with (folder/"rows.jsonl").open("x", encoding="utf-8") as out:
            for ident, case in material(panel).items():
                body = wire(request(profile, case))
                row = dict(id=ident, request=body, request_sha256=sha(body), start=time.time())
                try:
                    response = http("/v1/chat/completions", body, 1800)
                except HTTPError as exc:
                    row.update(error=str(exc),response=exc.read().decode("utf-8",errors="replace"))
                except (URLError, TimeoutError, ConnectionError) as exc:
                    row.update(error=str(exc))
                else:
                    row["response"] = response
                row["end"] = time.time()
                if "response" in row:
                    row["response_sha256"] = sha(row["response"])
                out.write(wire(row)+"\n")
                out.flush()


def archive(stand, panel):
    data = {}
    for profile in ORDER:
        folder = stand/"runs"/(panel+"-"+profile)
        if not folder.exists():
            continue
        def lines(name):
            return [json.loads(v) for v in (folder/name).read_text(encoding="utf-8").splitlines()]
        data[profile] = dict(meta=json.loads((folder/"meta.json").read_bytes()),
                             rows=lines("rows.jsonl"),resources=lines("resources.jsonl"))
    with (DIR/(panel+"-raw.json.gz")).open("xb") as out:
        out.write(gzip.compress(wire(data).encode(),mtime=0))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stand", type=Path)
    cli.add_argument("panel", choices=("smoke","main"))
    cli.add_argument("action", choices=(*ORDER,"archive"))
    opt = cli.parse_args()
    if opt.action == "archive":
        archive(opt.stand.resolve(), opt.panel)
    else:
        run(opt.stand.resolve(), opt.panel, opt.action)
