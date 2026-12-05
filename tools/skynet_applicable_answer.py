"""Core 0.26 laboratory publication view over the intact 0.25 evidence bank."""
import re

import skynet_natural_revision as previous


class Conversation(previous.Conversation):
    def target(self,slot):
        if self.used and slot["id"] in (getattr(self,"unresolved_scope",None) or set()):
            return None
        return super().target(slot)

    def continue_task(self,*a,**kw):
        out=super().continue_task(*a,**kw)
        self.continuation_error=out.get("reason") if out["state"]=="failed" else None
        return out

    def finish(self):
        out=super().finish()
        if self.continuation_error:
            out["continuation_error"]=self.continuation_error
        return out

    def receive(self, reply):
        # "Только во втором пункте:" scopes an edit; it does not describe a source condition.
        normalized=re.sub(r"(^|[;.!?\n]\s*)только\s+((?:в|во) (?:первом|втором|третьем|четвертом) пункте\s*:)",
                          r"\1\2",reply,flags=re.I) if len(reply)<=300 else reply
        super().receive(normalized)
        original=[p.strip() for p in re.split(r"[;.!?\n]+",reply) if p.strip()]
        for decision,utterance in zip(self.decisions,original):
            decision["text"]=utterance
        self.unresolved_scope = None
        if all(d["event"] for d in self.decisions):
            return
        # Only an exclusive scope envelope licenses publication of the complement.
        # Otherwise a still-unread instruction could revise any of the earlier slots.
        active = [s["id"] for s in self.slots if s["active"]]
        scope = set(active)
        parts = [p.strip() for p in re.split(r"[;.!?\n]+", reply) if p.strip()]
        if len(parts) == len(self.decisions) and len(reply) <= 300:
            last = parts[-1].casefold() if parts else ""
            match = re.fullmatch(r"только\s+(?:в|во) (первом|втором|третьем|четвертом) пункте\s*:"
                                 r"\s*([^,:;]+)", last)
            if match and not re.search(r"\b(?:и\b|а\b|кроме|осталь|друг|пункт|перв|втор|трет|оба|все|послед|обе|кажд)", match[2]):
                n = ("первом","втором","третьем","четвертом").index(match[1])
                if n < len(active):
                    scope = {active[n]}
            # A single ordinal subject with a literal replacement has a known address
            # even if the direction of substitution or the edit itself remains open.
            masked=previous.d.goals.QUOTES.sub("МЕТКА",last)
            literal=re.fullmatch(r"(?:\w+:\s*)?(?:в|во) (перв|втор|трет|четверт)\w*(?: (?:части|пункте))? "
                                 r"(?:нуж[а-я]+|(?:теперь )?пусть будет) МЕТКА(?: вместо МЕТКА)?",masked)
            stems=("перв","втор","трет","четверт")
            if literal and stems.index(literal[1])<len(active):
                scope={active[stems.index(literal[1])]}
            keep=re.fullmatch(r"(перв|втор|трет|четверт)\w* (?:вопрос|пункт) [^,;]+,\s*"
                              r"(перв|втор|трет|четверт)\w* (?:пункт |вопрос )?(?:оставь как был[оа]?|оставь без изменений)",last)
            if keep and keep[1]!=keep[2] and stems.index(keep[2])<len(active):
                scope.discard(active[stems.index(keep[2])])
            for s in self.slots:
                if s["parent"] in scope or s.get("kind_from") in scope:
                    scope.add(s["id"])
        self.unresolved_scope = scope

    def answer(self):
        out = super().answer()
        held = getattr(self, "unresolved_scope", None)
        if held is None or out["state"] == "failed":
            return out
        for p in out["parts"]:
            if p["id"] in held:
                p.update(kind=None,object=None,label=None,claims=[],direct=[],gap="intent_under_revision",
                         issues=["intent_under_revision"])
        out.update(state="partial" if any(p["claims"] for p in out["parts"]) else "insufficient",
                   reason="clarify_revision",held=sorted(held))
        return out
