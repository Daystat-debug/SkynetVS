"""Offline recount. Never import Desktop, open local profiles or load model files."""
from pathlib import Path
from hashlib import sha256
import gzip
import json
import re
import sys
from nacl.signing import VerifyKey

ROOT = Path(__file__).resolve().parents[1]
E = ROOT/"docs/desktop/evidence"
INDEX = E/"sha256.json"
PIN = "eafb01874f83f2658c011d19f8106a1590feeee3241f9e9e81f80ecf535487c6"


def check(ok,reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def read(p):
    data = p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


def files(folder):
    return [p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts]


def inventory():
    active = [ROOT/"sv.py"]
    for folder in ("src","ops","verification","docs/desktop"):
        active.extend(files(ROOT/folder))
    return {p.relative_to(ROOT).as_posix():sha(p) for p in active if p!=INDEX}


def package():
    d = E/"package"
    check(sha(d/"test.pub")==PIN,"pin")
    key = VerifyKey((d/"test.pub").read_bytes())
    raw = key.verify((d/"manifest.json").read_bytes(),(d/"manifest.sig").read_bytes())
    m = json.loads(raw)
    check(m["channel"]=="local-test" and m["schema"]==1 and len(m["files"])==751,"package")
    root = ROOT/"src"
    check({f.relative_to(root).as_posix():sha(f) for f in files(root)}==m["sources"],"sources")
    check(m["zip"]=="ab4e8cd55a259dfa4b40951c0684db5cbbd6ae79fe41f4e21edc42eafed633ed","zip identity")
    print("signed inventory",len(m["sources"]),"sources",len(m["files"]),"members. ZIP requires sv.py verify")


def language():
    train = read(E/"training.json")
    for key,name in (("trainer","ops/fit.py"),("corpus","verification/intents.json"),
                     ("recipe","verification/nlu_recipe.json")):
        check(sha(ROOT/name)==train[key],key)
    check(train["sha256"]==read(ROOT/"src/skynet/resources.json")["nlu"]["sha256"]
          and train["export_max_abs_error"]<1e-8,"candidate")
    groups = read(ROOT/"verification/intents.json")["intents"]
    labels = [g["intent"] for g in groups]
    expected = [(g["intent"],i) for g in groups for i in range(len(g["examples"]))]
    matrix = read(E/"contracts.json.gz")["matrix"]
    check([(r[0],r[1]) for r in matrix]==expected and len(matrix)==799,"matrix")
    routes = {r[0] for r in matrix if r[4]==r[0]}
    check(set(labels)==routes and len(routes)==51,"coverage")
    registry = (E.parent/"parity.md").read_text("utf8")
    check(re.findall(r"^\| ([A-Z_]+) \|",registry,re.M)==labels,"parity")
    counts = re.findall(r"^\| ([A-Z_]+) \| (\d+)/(\d+) \|",registry,re.M)
    check(counts==[(label,str(sum(row[0]==label==row[4] for row in matrix)),
                    str(sum(row[0]==label for row in matrix))) for label in labels],"row counts")
    hit = sum(r[0]==r[2] for r in matrix)
    direct = sum(r[0]==r[4] for r in matrix)
    denied = sum(r[4]=="DENY" for r in matrix)
    check((hit,direct,denied)==(790,295,504) and train["fit_top1"]==hit,"fit and route")
    folded = read(E/"grouped.json.gz")
    check(sorted(r[1] for r in folded)==list(range(798)),"fold completeness")
    positions = {}
    seen = {}
    for g in groups:
        utterances = {" ".join(t.lower().replace("ё","е").split()).removesuffix(".") for t in g["examples"]}
        for i,s in enumerate(sorted(utterances,key=lambda t:sha256(t.encode()).digest())):
            positions[len(positions)] = (seen.setdefault(s,i%3),g["intent"])
    check(all(positions[i]==(fold,y) and prediction in routes and 0<=p<=1
              for fold,i,y,prediction,p in folded),"fold identities")
    score = sum(y==p for _,_,y,p,_ in folded)
    check(score==627,"folds")
    print("classes",len(routes),"fit",hit,"/ 799, direct",direct,"denied",denied,"grouped",score,"/ 798")


def runtime():
    check(sha(E/"runtime.json.gz")==sha(ROOT/"docs/foundation/evidence/run-1.json.gz"),"A trace")
    times = read(E/"text-ns.json")
    check(len(times)==120 and min(times)>0,"latency")
    test = read(E/"contracts.json.gz")
    clock = read(E/"clock.json.gz")
    check(test["guards"]==clock["guards"] and clock["matrix"]==test["matrix"],"clock repeat")
    guard = test["guards"]
    check(guard["injected_false_success_guard"]==["DENIED"]*15+["UNKNOWN"] and
          guard["recovered"]==["UNKNOWN","REVIEWED","UNKNOWN"] and len(guard)==17,"guards")
    check(["clock",2] in clock["application"] and test["application"]==test["offline"]==clock["offline"],"clock")
    for origin in ("source","exe"):
        d = read(E/(origin+".json"))
        check((d["classes"],d["settings"],d["timer"],d["chat"])==(51,97,1,["missing","proved"]),"probe")
        check([i for i,t,b in d["wav"] if b]==[0,2,4,6,7] and len(d["wav"])==10,"audio")
        check(d["clarify"]==["ASK","SUCCEEDED"] and
              [(k,b) for k,b,n in d["roundtrip"] if n>44]==[("SET_TIMER",True),("CANCEL_TIMER",False)],"voice")
        check(d["devices"] and d["audio_output"] and min(d["synthesis"].values())>44,"devices")
        check(set(d["synthesis"])=={"irina","pavel","ruslan"},"local synthesis")
        states = [row[2] for row in d["dialogue"]]
        check(states==["WAKE","review","review","IGNORED","IGNORED","review",
                       "IGNORED","review","IGNORED","review","DRAFT","review"],"dialogue")
        check([i for i,t,s,stop in d["dialogue"] if stop]==[2,10] and 59<=d["followup_seconds"]<=60,
              "stop or wake")
    flow = read(E/"experience.json")
    check(flow["delivery"]==[["чай","кофе"],["кофе"],[]],"queue after restart")
    check(flow["interaction"]==dict(context=True,draft="громче",expired=True,external=0,reset=True),"draft")
    check(sum(r[1]=="DENIED" for r in flow["temporal"])==11 and not flow["recording"]["capture"]
          and not flow["recording"]["outside"] and not flow["recording"]["overwrite"],"experience")
    mentions = flow["recording"]["mentions"]
    check(flow["recording"]["revoked"] and len(mentions)==105 and mentions.count("DENIED")==103
          and mentions.count("ANSWER")==2,"capture controls")
    cycle = read(E/"cycle.json")
    check(cycle["process_exit"]==0 and cycle["history"]==[
        ["RESTART_SKYNETVS","SUBMITTED"],["EXIT_SKYNETVS","SUBMITTED"]],"lifecycle")
    check([r["previous"] for r in cycle["rows"]]==[[],cycle["history"][:1]]
          and all(r["speed"]==103 and not r["visible"] for r in cycle["rows"]),"successor")
    ui = read(E/"ui.json")
    check(ui["privileges_reset"] and ui["restored_speed"]==96 and ui["lifecycle_cancelled"]
          and ui["tamper_rejected"]==["key","archive","signature"],"Qt")
    print("A p95 ms",sorted(times)[113]/1e6,"Qt, clock, voice, chat and recovery checked")


def live():
    def get(file):
        return read(E/"live"/(file+".json"))
    voice = get("voice-live")
    check(voice["decoder_completed"] and voice["played"] and voice["samples"]==51200
          and 0<voice["seconds"]<=5,"voice")
    rows = get("b16-live2")
    check(all(r["status"]=="SUCCEEDED" for r in rows) and rows[-1]["exists"] is False
          and rows[-2]["dimensions"]==[420,120] and rows[4]["readback"]=="Проверка\r\n","window")
    check(get("b16-music1")[-2][1]=="UNKNOWN" and get("restored")=={"paused":True,"restored":True},"volume")
    check([(r[0],r[1],r[4],r[5]) for r in get("player")]==[
        ("MUSIC_"+k,"SUCCEEDED",s,b) for k,s,b in (("PLAY","Playing",False),("NEXT","Playing",True),
        ("PREV","Playing",True),("PAUSE","Paused",False))],"music")
    check([get("desk-bapp"+str(i)+"--allow-one-editor")[0]["status"] for i in (1,2)]==
          ["UNKNOWN","SUCCEEDED"],"editor")
    check([r["status"] for r in get("desk-bapp2--allow-folder-sound-taskmgr")]==
          ["SUCCEEDED","SUBMITTED","UNKNOWN"],"system")
    check([r[2] for r in get("web")]==["SUBMITTED"]*3+["SUCCEEDED"],"web")
    screen = get("screen")
    check(screen["helper"]==read(ROOT/"src/skynet/resources.json")["recorder"]["sha256"]
          and not screen["mic"] and not screen["loopback"] and screen["indicator"]
          and screen["temporary_video_removed"] and screen["window_closed"],"video conditions")
    check(screen["events"]==[[skill,"SUCCEEDED","verified"]
          for skill in ("START_SCREEN_RECORDING","STOP_RECORDING")],"video trace")
    media = screen["media"]
    check(media["audio_streams"]==0 and media["decoded"]==2 and media["codec"]=="H264"
          and media["nonuniform"] and 2<media["span_s"]<5 and min(media["width"],media["height"])>0,"video")
    audio = get("loopback")
    check(audio["helper"]==screen["helper"] and not audio["screen"] and not audio["mic"]
          and audio["loopback"] and audio["indicator"] and audio["temporary_audio_removed"]
          and audio["window_closed"] and 1000<audio["elapsed_ms"]<=4000 and audio["bytes"]>0,
          "loopback conditions")
    check(audio["events"]==[[skill,"SUCCEEDED","verified"]
          for skill in ("START_AUDIO_RECORDING","STOP_RECORDING")],"audio trace")
    stream = audio["media"]
    check((stream["codec"],stream["channels"],stream["tracks"],stream["hz"])==("AAC",2,1,48000)
          and 1<stream["pcm_frames"]/stream["hz"]<=4,"audio decode")
    editor = get("editor")
    check(editor["closed"] and editor["reset"] and editor["window_info"]==["ANSWER"]*2,"editor lifetime")
    rows = editor["rows"]
    check(len(rows)==33 and all(r[4]=="SUCCEEDED" and 0<=r[6]<=r[7] for r in rows) and
          editor["journal"]==[[r[3],r[4]] for r in rows],"writes")
    check([k for k,code in editor["denials"]]==["no field","password","readonly","disabled"]+
          ["cancel","selection","target ABA","field changed","explicit deselection"]*2,"field guards")
    check([(v,t) for v,t,s,n in editor["wav"] if s==t and n>32000]==
          [("irina","доброе утро"),("pavel","сегодня хорошая погода")],"dictated waveforms")
    for i,(name,nl) in enumerate((("Edit","\r\n"),("RICHEDIT50W","\r"))):
        group = rows[16*i:16*i+16]
        check(all(r[0].lower()==name.lower() for r in group),"field")
        base = "Добрый день,"
        expected = ["","Добрый","Добрый день",base,base+nl,base+nl+"\t",base+nl+"\t🙂",
                    base+nl+"\t",base+nl,base,base+" открой блокнот","выключи диктовку",
                    editor["wav"][i][2],"выключи диктовку"]
        check([r[5] for r in group]==expected+expected[-1:]*2 and
              all(r[6]==r[7]==len(r[5].encode("utf-16-le"))//2 for r in group[:14]) and
              group[10][3]=="APPEND_DRAFT" and group[12][2]=="final" and
              group[14][3]=="DICTATION_MODE_OFF","text and offsets")
    print("live records checked, no device tests repeated")


if __name__=="__main__":
    if sys.argv[1:]==["--seal"]:
        with INDEX.open("x",encoding="utf-8",newline="\n") as f:
            json.dump(inventory(),f,indent=2,sort_keys=True)
            f.write("\n")
    check(read(INDEX)==inventory(),"evidence inventory")
    package()
    language()
    runtime()
    live()
    print("verified",sha(INDEX))
