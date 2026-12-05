"""Only recognition preferences live here. Existing voice preferences keep their original schema."""
import json
from dataclasses import asdict, dataclass
from modules.desktop_slots import bounded, write_json

@dataclass(frozen=True)
class Input:
    microphone: str = ""
    large: bool = False

    def __post_init__(self):
        if type(self.microphone) is not str or len(self.microphone)>512 or type(self.large) is not bool:
            raise ValueError("Недопустимый выбор микрофона или модели")

def read(profile):
    try:
        return Input(**json.loads(bounded(profile/"desktop-input.json",2048)))
    except FileNotFoundError:
        return Input()

def save(profile, choice):
    write_json(profile/"desktop-input.json",asdict(choice))

def devices():
    import sounddevice as sd
    hosts=sd.query_hostapis()
    out=[]
    for i,dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"]:
            title=f"{dev['name']} · {hosts[dev['hostapi']]['name']}"
            out.append((title,i))
    return out

def resolve(name):
    if not name:
        return None
    ids=[i for title,i in devices() if title==name]
    if len(ids)!=1:
        raise ValueError("Выбранный микрофон недоступен или неоднозначен")
    return ids[0]

def model_status(stt):
    decoder=stt.desktop_decoder if stt else None
    if not decoder:
        return "Малая активна" if stt and stt.get_lifecycle_telemetry().stream_active else "Ожидание запуска микрофона"
    state=decoder.state
    if state=="ready":
        return "Большая активна · малая в резерве" if decoder.using else "Большая готова · до границы фразы активна малая"
    if state=="absent":
        return "Малая активна · большая модель отсутствует"
    if state=="small:low_memory":
        return "Малая активна · большой требуется 9,5 ГиБ свободной памяти"
    if state=="loading":
        return "Загрузка большой · пока активна малая"
    return "Резерв: малая активна · отказ большой модели"
