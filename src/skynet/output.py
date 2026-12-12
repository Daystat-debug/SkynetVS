"""Default Windows render endpoints. A plan binds all three roles before the first write."""
from ctypes import HRESULT
from ctypes.wintypes import LPCWSTR
from dataclasses import dataclass
from hashlib import sha256
import time

import comtypes
from comtypes import CLSCTX_ALL, COMMETHOD, GUID
from pycaw.pycaw import AudioUtilities

from .profile import check


ROLES = ("Основной","Мультимедиа","Связь")
OPTIONS = ("headphones","speakers")
POLICY = GUID("{294935CE-F637-4E7C-A41B-AB255460B862}")


class IPolicyConfigVista(comtypes.IUnknown):
    """
    Более совместимый вариант интерфейса для переключения default audio endpoint.
    """
    _iid_ = GUID("{568B9108-44BF-40B4-9006-86AFE5B5A620}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetMixFormat"),
        COMMETHOD([], HRESULT, "GetDeviceFormat"),
        COMMETHOD([], HRESULT, "SetDeviceFormat"),
        COMMETHOD([], HRESULT, "GetProcessingPeriod"),
        COMMETHOD([], HRESULT, "SetProcessingPeriod"),
        COMMETHOD([], HRESULT, "GetShareMode"),
        COMMETHOD([], HRESULT, "SetShareMode"),
        COMMETHOD([], HRESULT, "GetPropertyValue"),
        COMMETHOD([], HRESULT, "SetPropertyValue"),
        COMMETHOD(
            [],
            HRESULT,
            "SetDefaultEndpoint",
            (["in"], LPCWSTR, "wszDeviceId"),
            (["in"], comtypes.c_int, "eRole"),
        ),
        COMMETHOD([], HRESULT, "SetEndpointVisibility"),
    ]


@dataclass(frozen=True)
class OutputDevice:
    id: str
    name: str

    def label(self):
        return self.name+" · "+sha256(self.id.encode()).hexdigest()[:10]


@dataclass(frozen=True)
class Outputs:
    active: tuple[OutputDevice,...]
    defaults: tuple[str,str,str]

    def device(self,key):
        choices = [d for d in self.active if d.id==key]
        check(len(choices)==1,"output_missing")
        return choices[0]

    def describe(self):
        return {name:self.device(key).label() for name,key in zip(ROLES,self.defaults)}


def defaults(enumerator):
    return tuple(enumerator.GetDefaultAudioEndpoint(0,i).GetId() for i in range(3))


def snapshot():
    enum = AudioUtilities.GetDeviceEnumerator()
    roles = defaults(enum)
    devices = AudioUtilities.GetAllDevices(data_flow=0,device_state=1)
    active = tuple(OutputDevice(d.id,d.FriendlyName or "Без имени") for d in devices)
    check(all(d.id for d in active) and len({d.id for d in active})==len(active)
          and roles==defaults(enum),"output_changed")
    view = Outputs(active,roles)
    for key in roles:
        view.device(key)
    return view


def level(key):
    endpoint = AudioUtilities.GetDeviceEnumerator().GetDevice(key)
    check(endpoint.GetId()==key and endpoint.GetState()==1,"output_missing")
    control = AudioUtilities.CreateDevice(endpoint).EndpointVolume
    scalar = float(control.GetMasterVolumeLevelScalar())
    check(0<=scalar<=1,"output_missing")
    return scalar,bool(control.GetMute())


def _write(role,key):
    policy = comtypes.CoCreateInstance(POLICY,interface=IPolicyConfigVista,clsctx=CLSCTX_ALL)
    check(policy.SetDefaultEndpoint(key,role) in (None,0),"output_switch_failed")


def configured(options):
    return (options.get("headphones",""),options.get("speakers",""),options.get("include_calls") is True)


@dataclass(frozen=True)
class Switch:
    selection: tuple
    before: tuple
    after: tuple
    device: OutputDevice
    volume: tuple
    caption: str

    @classmethod
    def plan(cls,skill,options):
        hp,sp,calls = selection = configured(options)
        check(hp and sp and hp!=sp,"configure_outputs")
        view = snapshot()
        old = view.defaults
        if skill=="AUDIO_OUTPUT_TOGGLE":
            check(old[0]==old[1] and old[1] in (hp,sp),"unknown_output")
            target = sp if old[1]==hp else hp
        else:
            check(skill in ("AUDIO_OUTPUT_HEADPHONES","AUDIO_OUTPUT_SPEAKERS"),"output_command")
            target = hp if skill=="AUDIO_OUTPUT_HEADPHONES" else sp
        device = view.device(target)
        new = (target,target,target if calls else old[2])
        check(new!=old,"unchanged")
        volume = level(target)
        rows = [f"Выход · {device.label()}",
                f"Громкость {round(100*volume[0])}% · "+("звук отключён" if volume[1] else "звук включён")]
        for role,(name,before) in enumerate(view.describe().items()):
            label = "без изменения" if new[role]==old[role] else device.label()
            rows.append(f"{name} · {before} → {label}")
        return cls(selection,old,new,device,volume,"\n".join(rows))

    def observe(self,options):
        check(configured(options)==self.selection,"configure_outputs")
        view = snapshot()
        check(view.device(self.device.id)==self.device and level(self.device.id)==self.volume,"output_changed")
        return view.defaults

    def fresh(self,options):
        return configured(options)==self.selection and self.observe(options)==self.before

    def apply(self,options):
        current = self.observe(options)
        check(current==self.before,"output_changed")
        for role,target in enumerate(self.after):
            if current[role]==target:
                continue
            check(self.observe(options)==current and target==self.device.id,"output_changed")
            _write(role,target)
            # Windows may couple console and multimedia. Never repeat an applied write.
            end = time.monotonic()+1
            while True:
                observed = self.observe(options)
                check(all(x in (prev,want) for x,prev,want in zip(observed,current,self.after)),
                      "output_changed")
                if observed[role]==target:
                    break
                check(time.monotonic()<end,"output_unconfirmed")
                time.sleep(.04)
            current = observed

    def verified(self,options):
        if self.observe(options)!=self.after:
            return False
        time.sleep(.12)
        return self.observe(options)==self.after
