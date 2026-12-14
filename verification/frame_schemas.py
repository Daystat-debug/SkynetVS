"""Operation inventory for the transfer experiment. No utterance patterns or decisions."""
from dataclasses import dataclass

import frames as v1


@dataclass(frozen=True)
class Schema:
    object: str
    slot: str
    question: str
    literal: bool = False
    markers: tuple = ()
    implicit_heads: tuple = ()
    incompatible: tuple = ()


WEB = "SEARCH_WEB"
SCHEMAS = {
    v1.APP: Schema("application", "app", "ask_target"),
    v1.TIMER: Schema("timer", "seconds", "ask_duration"),
    WEB: Schema("web", "query", "ask_search", True,
                ("в интернете", "в гугле", "в google"),
                ("гугли", "гуглите", "погугли", "погуглите", "загугли", "загуглите",
                 "гуглить", "погуглить", "загуглить"),
                ("на youtube", "на ютубе", "в яндексе", "в bing")),
}

VERBS = dict(v1.VERBS)
for word in ("найди", "поищи", "ищи", "гугли", "погугли", "загугли"):
    VERBS[word] = VERBS[word+"те"] = ((WEB,), "imperative")
for word in ("найти", "искать", "поискать", "гуглить", "погуглить", "загуглить"):
    VERBS[word] = ((WEB,), "infinitive")

SLOTS = {schema.slot: op for op, schema in SCHEMAS.items()}
SLOTS["number"] = v1.TIMER
