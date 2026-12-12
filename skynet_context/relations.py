"""Local relation witnesses. No choice of command or authority over effects."""
from dataclasses import dataclass
import re

from skynet_nlu.surface import FORMS


@dataclass(frozen=True, order=True)
class Link:
    start: int
    end: int
    role: str


# Operators with scope beyond a noun phrase must never be treated as free content.
SCOPE = frozenset("""
не нет нельзя запрещено без никогда ни только кроме лучше пусть надо нужно если раз когда
спустя перед до после потом скоро позже завтра через во время вчера раньше позже сначала при
давай давайте может возможно или либо но отмена отбой стоп вместо то иначе бы для зачем
вдруг фраза фразу реплика команду команда слова слово пример примера примере команды команд
вариант варианта текста текст диктовки диктовка записи просьба просьбу цитаты
объясни напомни показать рассказать написать подскажи спроси запись шутки теста
отмены отменить запрета отказа запрет отложи запусти открой закрыть открыть условии
нажми нажмите нажимай сделай сделайте делай включай выключай удали отправь позвони
выйди распечатай выбери добавь поставь проверь сохрани введи покажи запиши установи
сомневаюсь ошибке например дословно значит что произнеси прошу цитирую объясняю
требую могу хочу думаю боюсь запрещаю откладываю планирую предлагаю повторяю отменяю
""".split())
# Reported or hypothetical speech is never a background fact in this grammar.
SPEECH = re.compile(r"(?:.*(?:сказ|говор(?:ил|ю|ит|и|я|ят|им|ишь)|произнос|просил|пиш|напиш|печат|цитир|спрос|(?<!с)чита|упом|"
                    r"переда|напомн|слыш|покаж|объясн|команд|повтор|попрос|инструкц|отмен|запре|"
                    r"писал|пишу|произнес|предлож|формулир|посовет|указал|обещал|дикт|передум|"
                    r"совет|пример|слово|фраз|шутк|цитат|отказ|отлож|запуск|открыт[ьи]|закрыт[ьи]).*)")
SOFT = {"слушай","послушай","слушайте","эй","привет","ладно","так","ну","теперь",
        "быстро","скорее","поскорее","срочно","плиз","побыстрее",
        "окей","хорошо","да","пожалуйста","мне","сейчас","уже","просто","все","еще"}
ADDRESS = {"помощник","скай","скайнет","skynet","друг"}
# Derivations of completion/state, as distinct from reports of what someone said.
STATE = re.compile(r"(?:закончил|законч(?:ил|ен)|заверш(?:ил|ен)|сохранил|сохранен|"
                   r"дописал|доделал|дочитал|проверил|посчитал|посмотрел|разобрал|поставил|"
                   r"вернул|передумал|устал|отдохнул|поел|ушел|пришел|готов|"
                   r"начал|начат|закипел|кипит|остыл|набралас|поднял|испе[кч]|"
                   r"завис|работаю|работает|готовлю|собираюсь|собрал|"
                   r"загрузил|загружен|открыл|открыт|закрыт|включен|запущен|"
                   r"отправил|прош[её]л|истек|выш[е]?л|сделал|нашел|освободил|"
                   r"собран|звонит|пора|опаздываю|спешу)(?:а|о|и|ы|ся|ась|ось|ись|ь)?")
# Generic perfective morphology is accepted only with first-person evidence.
PAST = re.compile(r"(?:пере|про|за|до|со|с|вы|по|рас|на|под|от|у|в|при|из|раз|об)[а-я]{2,}(?:ил|ал|ел)(?:а|и)?")
MOTIVE = re.compile(r"(?:пере|про|за|до|со|с|вы|по|рас|на|под|от|у|в|при|из|раз|об)?"
                    r"[а-я]{2,}(?:ть|ться|ти|тись|чь|чься)")
GOAL = {"хочу","хотим","надо","нужно","пора","собираюсь","планирую","буду","решил","решила"}
STOP_WORDS = {"я","мы","мне","себе","у","меня","нас","уже","все","совсем","давно","наконец",
              "сейчас","еще","тут","только","что","как","раз","теперь","просто","снова","опять"}
GENITIVE = re.compile(r"[а-я]{2,}(?:а|я|и|ы|ей|ов|ев|ок|ек|ии|ия|их|ых|ого|его|ью|ет|ат|ут|ин|иц|ел)")
VERBAL = re.compile(r".*(?:ли|лась|лось|лись|лся|ла|ло|ит|[аеуояи]ет|ют|йте|[ауяыий]й|ть|[йсдз]ти|л)$")


def content(a):
    w = a.word
    return (a.kind=="word" and w not in FORMS and w not in SCOPE and not SPEECH.fullmatch(w)
            and re.fullmatch("[а-я]{2,32}",w) is not None)


def noun_group(seq,temporal=False):
    # A bounded, non-clausal complement with a case-marked final word.
    if len(seq)==1 and seq[0].word in {"меня","нас","себя"}:
        return True
    if len(seq)>=3 and seq[-2].word=="с" and content(seq[-1]) and seq[-1].word.endswith(
            ("ом","ем","ой","ей","ами","ями","ью")):
        return noun_group(seq[:-2])
    if len(seq)>1 and seq[0].word.endswith(("ия","ки")) and content(seq[-1]) and seq[-1].word.endswith("е"):
        return noun_group(seq[:-1])
    return (1<=len(seq)<=4 and all(content(a) and (not VERBAL.fullmatch(a.word)
            or a.word.endswith("ий") or len(seq)>1 and a.word.endswith(("ла","ости"))
            and (temporal or seq[0].word.endswith(("ия","ки","та","ра","ни")))) for a in seq)
            and (GENITIVE.fullmatch(seq[-1].word) is not None or seq[-1].word.endswith("ий") or len(seq)>1
                 and seq[0].word.endswith(("ия","ки","та")) and
                 re.fullmatch("[а-я]{2,}[бвгджзклмнпрстфхцчшщ]",seq[-1].word) is not None))


def location(seq):
    # Collect a place and its descriptive tail. Safety independently requires
    # positive evidence of an environmental state in license.situation.
    return (2<=len(seq)<=6 and seq[0].word in ("в","на") and content(seq[1])
            and seq[1].word.endswith(("е","ах","ях","ии","у"))
            and all(content(t) or t.word in {"я","один","одна"} for t in seq[2:]))


def argument(words):
    # Only a dependent adjective can relax the ending heuristic: a final
    # imperative-like token is still refused.
    return len(words)<=6 and all((content(a) or a.word in {"в","к","с","по","на","из","мне","у","я"})
                                and (not VERBAL.fullmatch(a.word) or a.word.endswith(("ость","ости","остей"))
                                     or a.word in {"память","сеть","печать","часть","путь"}
                                     or a.word.endswith(("йл","йла","йлу","йлы","ал","ол"))
                                     or i+1<len(words) and a.word.endswith(("ый","ий","ой"))
                                     or len(a.word)<=3 and a.word.endswith("й")) for i,a in enumerate(words))


def relation(seq):
    """Classify a complete dependent constituent. Positions supplied by the caller."""
    if not seq:
        return ""
    w = [t.word for t in seq]
    if len(seq)==1 and w[0] in ADDRESS|SOFT:
        return "address" if w[0] in ADDRESS else "discourse"
    if w[0]=="для" and noun_group(seq[1:]):
        return "purpose"
    if w in (["на","компьютере"],["на","ноутбуке"],["у","меня"],["на","экране"],
             ["на","рабочем","столе"],["прямо","теперь"],["на","этом","компьютере"]):
        return "location"
    if w in (["он","мне","больше","не","нужен"],["мне","он","больше","не","нужен"],
             ["он","уже","не","нужен"],["он","больше","не","нужен"]):
        return "redundant"
    # 'до' governs a nominal event, not an imperative, in a quantified horizon.
    event = w[0]=="до" and len(w)>3 and w[2]=="осталось"
    if len(seq)>12 or any(t.kind in ("neg","join","contrast","prompt","noun","object_of","timer")
                          or t.word in FORMS or SPEECH.fullmatch(t.word) and not (
                              event and i==1 and t.word in ("запуска","открытия","закрытия"))
                          for i,t in enumerate(seq)):
        return ""
    if (location(seq) or w[0] in ("я","мы") and location(seq[1:])):
        return "setting"
    if w[0]=="сейчас" and len(w)>1 and w[1]=="у" and relation(seq[1:])=="setting":
        return "setting"
    if w[:2] in (["у","меня"],["у","нас"]) and len(w)>2 and argument(seq[2:]):
        return "setting"
    if w[0] in ("я","мы") and w[-1] in ("дома","здесь","рядом","тут","занят","занята","свободен") and all(
            t in {"уже","сейчас","теперь","еще"} for t in w[1:-1]):
        return "setting"
    if w[0]=="осталось" and "до" in w:
        from skynet_nlu.policy import seconds
        i = w.index("до")
        if noun_group(seq[i+1:],temporal=True):
            try:
                seconds(seq[1:i])
                return "horizon"
            except ValueError:
                return ""
    if w[0]=="до" and "осталось" in w:
        from skynet_nlu.policy import seconds
        i = w.index("осталось")
        if noun_group(seq[1:i],temporal=True) or event and w[1] in ("запуска","открытия","закрытия"):
            try:
                seconds(seq[i+1:])
                return "horizon"
            except ValueError:
                return ""
    if w[:2] in (["потому","что"],["так","как"]):
        return ""
    if w[0] in ("чтобы","чтоб"):
        body = seq[1:]
        if body and body[0].word in ("я","мы","мне"):
            body = body[1:]
        if body and body[0].word in ("успел","успела","смог","смогла","мог","могла","успеть","смочь"):
            body = body[1:]
        if body and MOTIVE.fullmatch(body[0].word) and argument(body[1:]):
            return "intent"
    start = 0
    while start<len(w) and w[start] in STOP_WORDS-{"что","только","как","раз"}:
        start += 1
    if start<len(w) and w[start] in GOAL:
        body = seq[start+1:]
        while body and content(body[0]) and body[0].word.endswith(("о","ее")):
            body = body[1:]
        if body and MOTIVE.fullmatch(body[0].word) and argument(body[1:]):
            return "intent"
    # Ongoing activity with explicit speaker/time anchor and a nominal object.
    if (0<start<len(seq)-1 and ("я" in w[:start] or "сейчас" in w[:start])
            and content(seq[start]) and re.fullmatch("[а-я]{4,}(?:аю|яю|ую|жу|лю|чу|ю)",w[start])
            and not w[start].endswith(("кажу","скажу","велю","молчу","учу","шучу"))
            and argument(seq[start+1:])):
        return "activity"
    facts = [i for i,t in enumerate(seq) if STATE.fullmatch(t.word)
             or w[0] in ("я","мы") and PAST.fullmatch(t.word)]
    if len(facts)!=1:
        return ""
    idx = facts[0]
    rest = [t for i,t in enumerate(seq) if i!=idx and t.word not in STOP_WORDS-{"что","только","как","раз"}
            and not (i==0 and t.word in SOFT|ADDRESS)]
    if len(rest)==1 and rest[0].kind=="app" and w[idx] in {
            "открыт","закрыт","включен","запущен","завис","работает"}:
        return "state"
    # The complement of a completed transitive fact can have an ambiguous
    # ending (a noun in the object position). Require an explicit actor and
    # a single non-control token. Never extend across a second proposition.
    if argument(rest) or (w[0] in ("я","мы") and len(rest)==1 and seq[-1]==rest[0]
                          and content(rest[0]) and not MOTIVE.fullmatch(rest[0].word)
                          and not rest[0].word.endswith(("й","йте"))):
        return "fact"
    return ""
