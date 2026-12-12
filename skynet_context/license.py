"""A second, monotone context veto, independent of span generation and ranking."""
import re

# An action inside a transmitted string is not addressed to the assistant.
# Includes passive and impersonal reporting, instructions and source objects.
REPORT = re.compile(
    r"(?:.*(?:цитат|напечат|зачита|пиш|напиш|писал|писан(?:о|а|ы)?$|переписа[лн]|приведен|показан|"
    r"указан|введен|опубликован|продикт|воспроиз|выведен|произнес|напомн|предложил|"
    r"сообщил|требовал|рассказ|говори|сказа|дикту|озвуч|повтори|инструкц|"
    r"означа|звучит|попрос|просил|прочита|зачит|изображен|упомян|отображ|просят|"
    r"предлага|объясн|подсказ|совету|надпис|транскри|формулиров|текст|пример|цитир|"
    r"сообщение$|записк|табличк|вывеск|заметк|заголов|объявлен|предпис|команд|реплик|фраз|слоган|пересказ|титр|лозунг|необходимо).*)")
# Locatives can introduce an entire document or audio source. Require an
# independently grounded physical setting or a first-person state instead.
PHYSICAL = frozenset("""
кухне работе столе улице комнате доме офисе коридоре зале даче квартире дороге саду
магазине плите духовке тренировке занятии встрече балконе машине дворе автобусе
""".split())
PASSIVE = re.compile(r".*(?:ано|ено|аны|ены|ется|ются|ится|атся|ятся|ан|ен|ана|ена)$")


# A place alone does not license swallowing free text that follows it.
# Closed semantic types here are deliberate. A new circumstance can lose
# coverage, but cannot obtain authority just because its speaker is unknown.
EVENTS = frozenset("""
перерыв звонок встреча совещание урок занятие тренировка репетиция экзамен лекция
работа обед ужин завтрак пробежка перемена пауза вебинар собрание конференция
собеседование созвон консультация концерт занятие практика смена гости
""".split())
ENVIRONMENT = frozenset("""
жарко холодно темно светло шумно тихо душно тепло прохладно сыро пусто
""".split())
OBJECTS = {"столе":{"документы","бумаги","счета","фотографии"},
           "плите":{"макароны","каша","суп","вода","картошка","рис"}}


def situation(words):
    if words[0]=="сейчас" and len(words)>1:
        words = words[1:]
    if words[:2] in (["у","меня"],["у","нас"]):
        return words[-1] in EVENTS and all(w in ("сейчас","уже","сегодня") for w in words[2:-1])
    if words[0] in ("я","мы"):
        words = words[1:]
        if words and words[0] not in ("на","в"):
            return words[-1] in {"дома","здесь","рядом","тут","занят","занята","свободен"}
    if len(words)<2 or words[0] not in ("в","на") or words[1] not in PHYSICAL:
        return False
    tail = words[2:]
    if not tail or tail in (["я","сегодня","один"],["я","один"],["я","сегодня","одна"],["я","одна"]):
        return True
    return len(tail)==1 and (tail[0] in ENVIRONMENT or tail[0] in OBJECTS.get(words[1],()))


def licensed(tokens,links):
    if not links:
        return True
    if any(t.word==":" for t in tokens):
        return False
    for link in links:
        part = tokens[link.start:link.end]
        words = [a.word for a in part]
        if not words or any(REPORT.fullmatch(w) for w in words):
            return False
        if link.role=="setting":
            if not situation(words):
                return False
            # A positively verified nominal event can coincide with a
            # passive adjective ending. An unknown predicate cannot pass.
            if any(PASSIVE.fullmatch(w) and w not in EVENTS for w in words):
                return False
        if link.role=="activity" and any(w.startswith(("чита","повтор","набира","расска","переда"))
                                         for w in words):
            return False
    return True
