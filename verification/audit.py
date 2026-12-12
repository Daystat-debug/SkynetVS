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
PIN = "fce0cd37a02af9eb053c0ef942304882af74c376be2ef0a72a9ec87ae7c04843"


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
    check(m["channel"]=="local-test" and m["schema"]==1 and len(m["files"])==753,"package")
    check(m["files"]["assets/media_check.exe"]==
          read(ROOT/"src/skynet/resources.json")["inspector"]["sha256"],"inspector pin")
    check(m["files"]["_internal/skynet/vosk_ru.json"]==sha(ROOT/"src/skynet/vosk_ru.json")
          and not any("model_large" in name or "vosk-packs" in name for name in m["files"]),"external pack")
    root = ROOT/"src"
    check({f.relative_to(root).as_posix():sha(f) for f in files(root)}==m["sources"],"sources")
    check(m["zip"]=="b3ee82847a5dafd0d48522eecc9ec40987cee08191a25251030d00e4e1289778","zip identity")
    print("signed inventory",len(m["sources"]),"sources",len(m["files"]),"members. ZIP requires sv.py verify")


def recovery():
    report = read(E/"recovery.json")
    doc = read(E/"package/manifest.json")
    check(report["revision"]=="d4d7ce615c7d7482eac3e26a4a0b6a3cc473304d" and
          report["archives"]==["24251b61db8cec0dfe17c602da2a78e34f2e478118cda0ebce30590819697fb4",doc["zip"]],
          "recovery inputs")
    check(report["damage"]==[doc["files"]["_internal/skynet/resources.json"],sha256(b"{}").hexdigest()],
          "damaged resource")
    fake = b"".join((12).to_bytes(4,"big")+t+b"test" for t in (b"ftyp",b"moov",b"mdat"))
    check(report["false_container"]==dict(code=1,error="ValueError: recording_decode",result=False,
                                          sha256=sha256(fake).hexdigest()),"negative EXE probe")
    rows = report["events"]
    a,b = (rows[i]["pair"][0] for i in (0,3))
    check(a!=b and all(re.fullmatch("slot-[0-9a-f]{12}",s) for s in (a,b)),"distinct slots")
    old = "c6ff4e61b1841f3d92275b06bdc3f69ddb829abd024371aed983d7342ac667d2"
    x,y,z = [a,None],[b,a],[a,b]
    expected = [
        ("initial",old,x),("concurrent","deployment busy",x),("before",81,x),("after",82,y),
        ("installed",doc["files"]["SkynetVS.exe"],y),("stale","stale rollback",y),
        ("wrong_key","untrusted test key",y),("extra_file","slot changed",y),
        ("invalid","invalid active marker",None),("damaged_active","slot changed",y),
        ("rollback",old,z),("replay","stale rollback",z),("damaged_previous","slot changed",z),
        ("different_sources","source mismatch",z),("recovered",old,z)]
    check(rows==[dict(event=e,result=r,pair=p) for e,r,p in expected],"recovery transitions")
    c = report["cycle"]
    history = [[k,"SUBMITTED"] for k in ("RESTART_SKYNETVS","EXIT_SKYNETVS")]
    check(c["process_exit"]==0 and c["history"]==history and
          c["rows"]==[dict(previous=history[:i],skill=k,speed=103,status=s,visible=False,
                           lesson=("LEARNED","GREET")[i])
                      for i,(k,s) in enumerate(history)],"recovered process")
    print("recovery",len(rows),"observations, 2 process interruptions, previous EXE restarted")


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
    check((hit,direct,denied)==(790,447,352) and train["fit_top1"]==hit,"fit and route")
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


def pcm_stats(row,rate):
    return row["rate"]==rate and 0<row["peak"]<=32768 and 0<row["frames"]<=rate*180


def media_report(data):
    cases = {"tone.m4a":(["AAC"],2005),"video.mp4":(["H264"],2000),"both.mp4":(["AAC","H264"],6207)}
    check(data.keys()==cases.keys(),"fixtures")
    for name,(expected,ms) in cases.items():
        report = data[name]
        check(report["seek"]==(ms>4000) and report["ms"]==ms
              and sorted(s["codec"] for s in report["tracks"])==expected,"media scope")
        for t in report["tracks"]:
            check(t["samples"]>0 and t["first_ms"]==0 and ms-1000<=t["last_ms"]<=ms,"media span")
            if t["codec"]=="AAC":
                check(t["channels"]==2 and t["rate"]==48000,"decoded PCM")
            else:
                check(t["width"]==320 and t["height"]==192,"decoded frames")


def capture_checks(data):
    check(data["invalid"]==["recording_decode","recording_streams","recording_streams","recording_mode"]
          and data["changed"] and data["enabled_mentions"]==105 and
          data["streams"]==read(E/"exe.json")["containers"]["tone.m4a"]
          and re.fullmatch("[0-9a-f]{64}",data["export_sha"]),"export contract")
    scopes = data["scopes"]
    commands = [(1,0,0),(1,1,0),(1,0,1),(1,1,1),(0,1,0),(0,0,1),(0,1,1)]
    check(len(scopes["negative"])==10 and all(r[1]=="DENIED" for r in scopes["negative"]),"unsafe request")
    rows = scopes["rows"]
    check(len(rows)==28 and len(set(r[0] for r in rows))==7,"source combinations")
    for i,(text,mic,loop,status,plan) in enumerate(rows):
        expect = list(map(bool,commands[i%7]))
        ok = (not expect[1] or mic) and (not expect[2] or loop)
        check(text==rows[i%7][0] and (mic,loop)==(i//14==1,i//7%2==1) and
              (status,plan)==(("ASK",expect) if ok else ("DENIED",None)),"scope escalation")


def speech():
    files = read(ROOT/"src/skynet/vosk_ru.json")
    version = sha256(json.dumps(files,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    d = read(E/"speech.json")
    check(d["files"]==len(files)==38 and d["bytes"]==sum(v[0] for v in files.values())==3691640335 and
          version==d["version"]=="44bc2b619f376070a35059d7f6a06d44934d5c758eaf8bd4b65348e68acfa970","pack")
    check(d["stages"]==["cancelled","failed","ready","failed"] and d["large"]=="memory","import")
    cmd = "поставь таймер на пять минут"
    check(d["missing"]==cmd and d["heard"]==[cmd] and
          d["conflicts"]==dict(rejected=4,transferred="громче",external=0),"speech fallback")
    check(d["preview"][:4]==["Скайнет на связи.","pavel",12,112] and pcm_stats(d["preview"][4],16000),
          "voice preview")
    for origin in ("source","exe"):
        row = read(E/(origin+".json"))
        check(row["pack"]==version and row["decoder"]==dict(model="small",agreement=cmd,fallback=cmd,
              conflict=dict(status="DISAGREEMENT",text="отмени таймер",suggestion=cmd),exit="failed"),
              "paired process")
    print("Vosk package verified, small decoder fallback, no large-model inference")


def destinations():
    expected = [["Google","SEARCH_WEB","https://www.google.com/search?q=C%2B%2B+%26+Qt"],
                ["YouTube","SEARCH_YOUTUBE","https://www.youtube.com/results?search_query=C%2B%2B+%26+Qt"]]
    for name in ("source","exe"):
        check(read(E/(name+".json"))["search"]==expected,"two-turn search")
    row = read(E/"experience.json")["destinations"]
    kinds = ["OPEN_URL","SEARCH_WEB","SEARCH_YOUTUBE","LOCK_SCREEN","EMPTY_RECYCLE_BIN","AUDIO_OUTPUT_HEADPHONES"]
    check(row["revoked"]==[[skill,"stale_target"] for skill in kinds] and not row["called"],"revocation")
    check(row["refused"]==["expiry","replacement","reuse","disabled","approval"] and
          len(set(row["invalid"]))==10 and "«маяк C# & Go»" in row["prompt"] and
          row["prompt"].endswith("https://www.google.com/search?q=%D0%BC%D0%B0%D1%8F%D0%BA+C%23+%26+Go"),
          "search dialogue")
    print("search drafts 2, revoked plans 6, no browser or system calls")


def runtime():
    destinations()
    speech()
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
        for voice in d["synthesis"]:
            sample = d["waveforms"][voice]
            check(pcm_stats(sample,22050 if voice=="ruslan" else 16000) and
                  d["synthesis"][voice]>=sample["frames"]*2+44,"speech signal")
        media_report(d["containers"])
        queue = d["spoken_list"]
        check(queue["lines"]==256 and queue["chars"]==5387 and pcm_stats(queue["wave"],16000) and
              queue["summary"]=="Всего напоминаний — 256. Первое в списке на 1 января в 09:15:00. проверить почту",
              "spoken list")
        states = [row[2] for row in d["dialogue"]]
        check(states==["WAKE","review","review","IGNORED","IGNORED","review",
                       "IGNORED","review","IGNORED","review","DRAFT","review"],"dialogue")
        check([i for i,t,s,stop in d["dialogue"] if stop]==[2,10] and 59<=d["followup_seconds"]<=60,
              "stop or wake")
        greeting,timer = d["lessons"]
        check(greeting==["доброе утро","доброе утро","GREET","LEARNED","доброе утро","ANSWER",0,"DENIED"]
              and timer[:6]==["пора заваривать чай","пора заваривать чай","180","LEARNED",
                               "пора заваривать чай","ASK"] and 179<=timer[6]<=180
              and timer[7]=="DENIED","voice lessons")
        ambient = d["standby"]
        trials = ambient["trials"]
        check([t["order"] for t in trials]==[[6,8,1],[4,6,0],[6,3],[6,4],[8,9]] and
              [t["state"] for t in trials]==["review","WAKE","IGNORED","IGNORED","review"]
              and all(t["samples"]>13*16000 and t["elapsed_ms"]>0 for t in trials),"long idle")
        check([t["text"] for t in trials]==[d["dialogue"][i][1] if i is not None else ""
              for i in [1,0,3,None,9]] and all(0<t["span_ms"]<=9000 for t in trials if t["text"]),
              "continuous endpoints")
        check(ambient["stop"]=="скайнет замолчи" and set(ambient["phrase"])=={"irina","pavel"}
              and min(ambient["phrase"].values())>1600,"stop and phrase")
    paired = read(E/"cadence.json")
    expected = {1:"поставь таймер на одну минуту",3:None,5:"громкость сорок два процента",
                7:"открой блокнот",8:None,9:"напомни через минуту проверить чай"}
    check([(r["i"],r["phase_ms"],r["expected"]) for r in paired]==
          [(i,ms,t) for i,t in expected.items() for ms in range(0,5400,900)]
          and len({r["pcm"] for r in paired})==36,"paired design")
    for mode,hits in (("bounded",13),("continuous",24)):
        check(all((r[mode][-1][2]=="review")==bool(r[mode][-1][3]) and
                  all(e[2]!="review" and not e[3] for e in r[mode][:-1]) for r in paired),"first review")
        check(sum(r[mode][-1][3]==r["expected"] for r in paired if r["expected"])==hits
              and not any(r[mode][-1][3] for r in paired if not r["expected"]),"paired outcome")
    check([(r["i"],r["phase_ms"],r["bounded"][-1][3]) for r in paired if r["bounded"][-1][3]
           and r["expected"]!=r["bounded"][-1][3]]==[(5,2700,"громкость сорок два")],"truncation")
    flow = read(E/"experience.json")
    narration = flow["narration"]
    [delivery] = narration["delivery"]
    check(narration["count"]==narration["lines"]==20 and pcm_stats(delivery["wave"],16000) and
          delivery["text"]=="Всего напоминаний — 20. Первое в списке на 1 января в 09:01:00. проверить почту"
          and narration["negative"]==[["silent","silent_speech"],["stereo","pcm"],["short","truncated_speech"]],
          "Qt narration")
    check(flow["standby"]==dict(blocked=["cancel","new context","device","target","echo","stale","long",
          "unaddressed","overlap"],choices=[["Отмена",False,"Отмена"],["Исправить",True,"Отмена"],
          ["Принять",True,"Отмена"]],external=0),"standby guards")
    check(flow["alerts"][:2]==["listening","released"] and [t for t,n in flow["alerts"][2:] if n>44]
          ==["чай","кофе"],"release before speech")
    check(flow["delivery"]==[["чай","кофе"],["кофе"],[]],"queue after restart")
    check(flow["interaction"]==dict(context=True,draft="громче",expired=True,external=0,reset=True),"draft")
    check(sum(r[1]=="DENIED" for r in flow["temporal"])==11 and not flow["recording"]["capture"]
          and not flow["recording"]["outside"] and not flow["recording"]["overwrite"],"experience")
    capture_checks(flow["recording"])
    mentions = flow["recording"]["mentions"]
    check(flow["recording"]["revoked"] and len(mentions)==105 and mentions.count("DENIED")==103
          and mentions.count("ANSWER")==2,"capture controls")
    indirect = flow["indirect"]
    check(indirect["prefixes"]==["не ","пример ","он сказал ","если будет время "] and
          indirect["rows"]==[[r[0],r[1]]+["DENY"]*4 for r in test["matrix"] if r[4]!="DENY"],"prefixes")
    lesson = flow["lessons"]
    check(len(lesson["refused"])==17 and all(row[2] in ("reserved_phrase","invalid_lesson","already_bound")
          for row in lesson["refused"]) and lesson["activation"]==1 and
          all(lesson[key] for key in ("stale","context","conflict","corruption","disabled")) and
          lesson["revived"]==lesson["unexpected"]==0,"personal phrases")
    expressions = flow["expressions"]
    check([r[1] for r in expressions]==["WEATHER","WEATHER","MUSIC_PREV","VOLUME_UP","VOLUME_DOWN",
          "PRESS_TAB","DICTATION_MODE_OFF","SYSTEM_STATUS"]+["DENY"]*9 and
          [r[2] for r in expressions[:2]]==["минске","санкт-петербурге"],"language scope")
    cycle = read(E/"cycle.json")
    check([r["lesson"] for r in cycle["rows"]]==["LEARNED","GREET"],"phrase after restart")
    check(cycle["process_exit"]==0 and cycle["history"]==[
        ["RESTART_SKYNETVS","SUBMITTED"],["EXIT_SKYNETVS","SUBMITTED"]],"lifecycle")
    check([r["previous"] for r in cycle["rows"]]==[[],cycle["history"][:1]]
          and all(r["speed"]==103 and not r["visible"] for r in cycle["rows"]),"successor")
    ui = read(E/"ui.json")
    check(ui["phrase"]=="GREET" and ui["privileges_reset"] and ui["restored_speed"]==96 and ui["lifecycle_cancelled"]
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
    recovery()
    language()
    runtime()
    live()
    print("verified",sha(INDEX))
