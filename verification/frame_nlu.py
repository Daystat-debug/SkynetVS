"""Direct product Understanding.read only, with the recording grammar isolated from its I/O."""
import ast
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from types import ModuleType

sys.path.insert(0,str(Path(__file__).resolve().parent))
import frames as v1
from skynet.intents import Intent


def grammar():
    # language imports recording.request. Load its two original pure functions and
    # constants verbatim, without recorder, profile, coordinator or action imports.
    name = "skynet.recording"
    code = v1.SRC/"skynet/recording.py"
    subset = []
    for node in ast.parse(code.read_bytes()).body:
        if isinstance(node,ast.FunctionDef) and node.name in ("request","object_type"):
            subset.append(node)
        if isinstance(node,ast.Assign) and node.targets[0].id in ("BEGIN","FINISH","SOUND"):
            subset.append(node)
    if len(subset)!=5 or name in sys.modules:
        raise RuntimeError("recording grammar")
    mod = ModuleType(name)
    mod.__dict__.update(Intent=Intent,re=re)
    exec(compile(ast.Module(body=subset,type_ignores=[]),str(code),"exec"),mod.__dict__)
    sys.modules[name] = mod


def run():
    grammar()
    from skynet.language import Understanding
    allowed = {"skynet","skynet.targets","skynet.temporal","skynet.intents","skynet.knowledge",
               "skynet.kernel","skynet.kernel.language","skynet.civil","skynet.language",
               "skynet.recording","skynet.search"}
    model = None
    if sys.argv[1]=="on":
        from skynet.classifier import Classifier
        allowed.add("skynet.classifier")
        data = Path(sys.argv[2]).read_bytes()
        if sha256(data).hexdigest()!=json.loads((v1.SRC/"skynet/resources.json").read_bytes())["nlu"]["sha256"]:
            raise ValueError("model pin")
        model = Classifier(data)
    elif sys.argv[1:]!=["off"]:
        raise ValueError("mode")
    if any(k.startswith("skynet") and k not in allowed for k in sys.modules):
        raise RuntimeError("unexpected dependency")
    nlu = Understanding(model)
    sys.addaudithook(v1.seal)
    rows = []
    for item in json.loads(sys.stdin.buffer.read()):
        if set(item)!={"text"}:
            raise ValueError("unexpected annotation")
        intent = nlu.read(item["text"],now=1767250800)
        rows.append(dict(skill=intent.skill,value=intent.value,lookup=intent.lookup,
                         rank=[[k,round(v,7)] for k,v in nlu.last]))
    sys.stdout.buffer.write(json.dumps(rows,ensure_ascii=False).encode())


if __name__=="__main__":
    run()
