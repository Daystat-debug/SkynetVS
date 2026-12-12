"""Exercise the actual Host, settings and role policy with all audio writes replaced."""
from unittest.mock import patch

from skynet import output
from skynet.desk import Desktop,DEFAULTS,settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check


PHONES = "переключи на наушники"
SPEAKERS = "переключи на колонки"
TOGGLE = "переключи звук"


class Fake:
    def reset(self,initial,mode):
        self.roles = list(initial)
        self.mode = mode
        self.writes = []
        self.after = 0
        self.volume = (.15,True)
        self.devices = tuple(output.OutputDevice(k,"same") for k in "ABCD")

    def snapshot(self):
        if self.roles[:2]==["B","B"] and self.mode=="drift":
            self.after += 1
            if self.after==3:
                self.roles[2] = "D"
        return output.Outputs(self.devices,tuple(self.roles))

    def write(self,role,key):
        self.writes.append([role,key])
        if self.mode=="error" and role==1:
            raise OSError("second role failed")
        self.roles[role] = key
        if self.mode=="coupled":
            self.roles[1] = key
        elif self.mode=="outside":
            self.roles[2] = "D"
        elif self.mode=="lost":
            self.devices = self.devices[:1]


def levels(c,port):
    """Route volume and mute through the production setter against a private scalar."""
    data = ["A",.42,False]
    writes = []
    rows = []
    class Endpoint:
        def SetMute(self,value,_):
            data[2] = bool(value)
            writes.append(["mute",value])
        def SetMasterVolumeLevelScalar(self,value,_):
            data[1] = value
            writes.append(["scalar",value])
    def state():
        return [data[0],round(data[1]*100),data[2]]
    with patch("skynet.win32.volume",lambda:(Endpoint(),data.copy())):
        for index,text in enumerate(("тише","громче","выключи звук","включи звук","громкость 37",
                                     "громче","громче","громче","громкость 100","громче","тише")):
            before = state()
            q = c.invoke("text",text)
            if q["status"]=="ASK":
                check("Мультимедиа" in q["preview"]["target"],"volume preview")
                if index==5:
                    port.options["volume_step"] = 10
                if index==6:
                    data[0] = "B"
                if index==7:
                    data[1] = .41
                result = c.invoke("approve",q["nonce"])
                check(c.invoke("approve",q["nonce"])["status"]=="DENIED","duplicate level")
            else:
                result = q
            rows.append([text,before,state(),result["status"],result["code"]])
            data[0] = "A"
        check(len(writes)==7 and [r[3] for r in rows]==["SUCCEEDED"]*5+["DENIED"]*3+
              ["SUCCEEDED","DENIED","SUCCEEDED"],"volume writes")
    return dict(rows=rows,writes=writes)


def trials(assets,uid):
    fake = Fake()
    fake.reset("AAC","")
    name = "desk-output-"+uid
    p = Windows(assets,Understanding(),DEFAULTS.copy())
    records = []
    with patch.object(output,"snapshot",fake.snapshot),patch.object(
            output,"level",lambda key:fake.volume),patch.object(output,"_write",fake.write):
        h = Host(name,True,platform=p)
        client = Console(h)
        try:
            view = Desktop(client,True)
            try:
                view.select(3)
                hp,sp = (view.widgets[k] for k in output.OPTIONS)
                labels = [hp.itemText(i) for i in range(1,5)]
                check(len(set(labels))==4 and all(s.startswith("same") for s in labels),"duplicate names")
                hp.setCurrentIndex(2)
                sp.setCurrentIndex(2)
                view.save()
                check(not p.options["headphones"] and "разные" in view.saved.text(),"same device")
                sp.setCurrentIndex(1)
                view.widgets["include_calls"].setChecked(True)
                view.widgets["volume_step"].setValue(7)
                view.save()
                check(output.configured(p.options)==("B","A",True),"settings")
                remembered = settings(h.profile.path/"settings.json")
                check(remembered["volume_step"]==7 and output.configured(remembered)==("B","A",False),"permission restored")
                fake.devices = fake.devices[:1]
                view.enumerate_outputs()
                check(hp.currentData()=="B" and "Недоступен" in hp.currentText(),"substitution")
                check(not fake.writes,"settings effect")
            finally:
                view.exit()
            def case(mode,text=PHONES,initial="AAC",calls=False):
                fake.reset(initial,mode)
                p.options.update(headphones="B",speakers="A",include_calls=calls)
                if mode=="legacy":
                    p.options["headphones"] = "same"
                if mode=="missing":
                    fake.devices = fake.devices[:1]
                q = client.invoke("text",text)
                if q["status"]=="ASK":
                    check(q["code"]=="windows" and "Связь" in q["preview"]["target"] and
                          "15%" in q["preview"]["target"],"review")
                    if mode=="permission":
                        p.options["include_calls"] = False
                    elif mode=="volume":
                        fake.volume = (.85,False)
                    elif mode=="changed":
                        fake.roles[2] = "D"
                    elif mode=="unplug":
                        fake.devices = fake.devices[:1]
                    elif mode=="cancel":
                        client.invoke("cancel")
                    r = client.invoke("approve",q["nonce"])
                    check(client.invoke("approve",q["nonce"])["status"]=="DENIED","duplicate approval")
                else:
                    r = q
                records.append([mode,initial,calls,text,fake.writes,"".join(fake.roles),r["status"],r["code"]])
                if r["status"]=="UNKNOWN":
                    check("частично" in r["message"] and client.invoke("text",PHONES)["code"]==
                          "disabled_or_unresolved","silent retry")
                    [row] = p.uncertain()
                    client.invoke("reviewed",row[0])
            case("separate")
            case("coupled",TOGGLE)
            case("speakers",SPEAKERS,"BBC")
            case("calls",TOGGLE,"AAC",True)
            case("calls only",PHONES,"BBC",True)
            case("split",TOGGLE,"ABC")
            case("foreign",TOGGLE,"DDC")
            case("unchanged",PHONES,"BBC")
            case("permission",calls=True)
            for mode in ("missing","legacy","volume","changed","unplug","cancel","error","outside","lost","drift"):
                case(mode)
            fake.reset("AAC","")
            audio = levels(client,p)
            journal = [list(r) for r in h.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
            return dict(source="synthetic roles",audio=audio,distinct=len(set(labels)),saved=list(output.configured(remembered)),
                        rows=records,journal=journal)
        finally:
            h.close()
