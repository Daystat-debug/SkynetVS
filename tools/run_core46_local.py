"""One offline llama.cpp session. Only unannotated text and shared knowledge enter requests."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import secrets
import socket
import subprocess
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request

import psutil

DIR = Path(__file__).resolve().parents[1] / "docs/maintenance/core_46"
HASHES = {
    "review": "882e8d2db44dc554fb0ea5077cb7e4bc49e7342a1f0da57901c0802ea21a0863",
    "qwen": "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785",
    "nemotron": "be5d9a656a51922f24f1f09a759cebb694e1f5d9728bf0ef9f8c972c5a0b5ef2",
}
REVIEW = """Прочти этот вопрос как независимый разметчик. Коротко выпиши дословно область, действие, вход и результат. Затем перечисли каждое условие или требование, процитируй его и укажи, к кому оно относится, включая вложенные события, отрицание и порядок. Если обозначение непонятно, назови его. Отметь неоднозначность, если она есть. Пиши по-русски, не отвечай на вопрос."""
HIDDEN = subprocess.CREATE_NO_WINDOW


def resource_sampler(pid, logfile, stop):
    proc = psutil.Process(pid)
    with logfile.open("x", encoding="utf-8") as out:
        while not stop.is_set():
            try:
                gpu = subprocess.check_output(["nvidia-smi", "--id=0", "--query-gpu=memory.used",
                         "--format=csv,noheader,nounits"], creationflags=HIDDEN, timeout=5)
                out.write(json.dumps([time.time(), proc.memory_info().rss, int(gpu)]) + "\n")
                out.flush()
            except (psutil.NoSuchProcess, subprocess.SubprocessError, ValueError):
                return
            stop.wait(0.35)


def run(stand, arm, panel):
    weights = stand / "models" / (arm + ".gguf")
    with weights.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == HASHES[arm]
    tag = arm + "-" + panel
    run_dir = stand / "runs" / tag
    run_dir.mkdir()
    runtime = stand / "runtime"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    key = secrets.token_hex(32)
    opener = build_opener(ProxyHandler({}))

    def http(path, data=None, timeout=90):
        body = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
        req = Request(f"http://127.0.0.1:{port}" + path, data=body,
                      headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
        with opener.open(req, timeout=timeout) as response:
            return json.load(response)

    env = {k: os.environ[k] for k in ("PATH","SYSTEMROOT","WINDIR","COMSPEC","PROCESSOR_ARCHITECTURE")
           if k in os.environ}
    for k in ("TEMP","TMP","TMPDIR","APPDATA","LOCALAPPDATA","USERPROFILE","HF_HOME",
              "XDG_CACHE_HOME","LLAMA_CACHE","GGML_VK_SHADER_CACHE_PATH"):
        env[k] = str(stand / ("tmp" if k in ("TEMP","TMP","TMPDIR") else "cache"))
    env["LLAMA_API_KEY"] = key
    args = [runtime / "llama-server.exe", "-m", weights, "--host", "127.0.0.1", "--port", str(port),
            "--offline", "--no-agent", "--no-ui", "--no-ui-mcp-proxy", "--no-slots", "--no-mmproj",
            "--device", "Vulkan0", "-ngl", "999", "-c", "8192", "-np", "1", "--cache-ram", "0",
            "--reasoning", "off", "--jinja"]
    questions = json.loads((DIR / "questions.json").read_text(encoding="utf-8"))
    control = sorted(k for k in questions if not k.startswith("H-"))
    history = sorted(set(questions) - set(control))
    ids = control if panel in ("blind", "keycheck", "repeat") else history + control
    random.Random(4601 if panel != "repeat" else 4602).shuffle(ids)
    if panel == "revision":
        ids = ["C02a","S01","S02","S09","S15","S24"]
    if panel == "revision2":
        ids = ["C07a","C07b","C09b","C10a","C10b"]
    if panel == "smoke":
        questions = {"smoke": "Сколько слов в строке «тихий вечер»?"}
        ids = ["smoke"]
    glossary = json.loads((DIR / "glossary.json").read_text(encoding="utf-8"))
    prompt = (DIR / "instruction.txt").read_text(encoding="utf-8") + "\n" + json.dumps(
                 glossary, ensure_ascii=False, separators=(",", ":"))
    if panel == "blind":
        prompt = REVIEW
    elif panel in ("revision","revision2"):
        prompt = ("Назови исследуемую операцию, из чего и что она получает. "
                  "Отдельно перечисли каждое условие дословно и назови его владельца. "
                  "Отличай момент вопроса от момента операции и форму пояснения от результата. "
                  "Не решай задачу. Дай короткую разметку по-русски.")
    with (run_dir / "runtime.log").open("xb") as log:
        proc = subprocess.Popen(args, cwd=run_dir, env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, creationflags=HIDDEN)
        stop = threading.Event()
        sampler = threading.Thread(target=resource_sampler, args=(proc.pid,run_dir/"memory.jsonl",stop))
        sampler.start()
        try:
            for _ in range(240):
                if proc.poll() is not None:
                    raise RuntimeError(f"server exited {proc.returncode}, see {run_dir}")
                try:
                    if http("/health", timeout=1).get("status") == "ok":
                        break
                except (URLError, TimeoutError):
                    pass
                time.sleep(0.5)
            else:
                raise TimeoutError("startup")
            listeners = psutil.Process(proc.pid).net_connections(kind="tcp")
            assert any(c.status == "LISTEN" and c.laddr == ("127.0.0.1", port) for c in listeners)
            try:
                opener.open(f"http://127.0.0.1:{port}/v1/models", timeout=3).close()
            except HTTPError as error:
                assert error.code == 401
            else:
                raise RuntimeError("authentication missing")
            with (run_dir / "outputs.jsonl").open("x", encoding="utf-8", newline="\n") as out:
                for ident in ids:
                    q = questions[ident]
                    request = dict(messages=[dict(role="user", content=prompt+"\n\nВопрос: "+q)],
                                   temperature=0, seed=46, max_tokens=512, cache_prompt=True,
                                   chat_template_kwargs={"enable_thinking": False})
                    if panel not in ("blind","revision","revision2"):
                        request["response_format"] = {"type":"json_object"}
                    start = time.time()
                    response = http("/v1/chat/completions", request)
                    choice = response["choices"][0]
                    item = dict(id=ident, start=start, end=time.time(), output=choice["message"]["content"],
                                finish=choice["finish_reason"], usage=response["usage"])
                    out.write(json.dumps(item, ensure_ascii=False) + "\n")
                    out.flush()
        finally:
            proc.terminate()
            proc.wait(timeout=20)
            stop.set()
            sampler.join()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stand", type=Path)
    cli.add_argument("arm", choices=HASHES)
    cli.add_argument("panel", choices=("smoke","blind","keycheck","revision","revision2","primary","repeat"))
    a = cli.parse_args()
    if a.panel != "smoke" and (a.panel in ("blind","keycheck","revision","revision2")) != (a.arm == "review"):
        cli.error("blind reader has a separate role")
    run(a.stand.resolve(), a.arm, a.panel)
