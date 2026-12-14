"""A small compositional language of questions about sequential durations. No actions."""
from itertools import product
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import frames as lexical

# Sense and optional genitive complement. New regular nouns do not need a duration to parse.
SENSES = {"зарядка":{"телефона":"питание","тела":"гимнастика"},
          "печать":{"текста":"распечатка","штампа":"оттиск"}}
PLURAL = {"займут","длятся","уложатся"}


def forms(word):
    if not re.fullmatch("[а-я]{2,28}",word):
        return []
    if word in ("печать","печати"):
        lemma = "печать"
    elif word.endswith("а"):
        lemma = word
    elif word.endswith("и" if word[-2] in "гкхшщжч" else "ы"):
        lemma = word[:-1]+"а"
    else:
        return []
    if lemma==word:
        return [(lemma,"nom.sg")]
    return [(lemma,"gen.sg"),(lemma,"nom.pl")]


def terms(group,case):
    """Enumerate case, count and sense under local agreement. Consume the entire constituent."""
    seq = group
    repeat = seq[0][0]=="дважды"
    if repeat:
        seq = seq[1:]
    if not seq:
        return []
    count = lexical.quantity(seq[0][0])
    if count is not None:
        if not 1<=count<=4 or case=="gen.sg" or repeat or seq[0][0] in ("один","два"):
            return []
        seq = seq[1:]
    if len(seq) not in (1,2):
        return []
    options = []
    morphology = forms(seq[0][0])
    for lemma,form in morphology:
        if form!=(("nom.sg" if count==1 else "gen.sg") if count else case):
            continue
        senses = SENSES.get(lemma,{"":lemma})
        for qualifier,sense in sorted(senses.items()):
            if len(seq)==2 and seq[1][0]!=qualifier:
                continue
            n = 2 if repeat else count or (None if form=="nom.pl" else 1)
            options.append(dict(name=sense,count=n,lemma=lemma,form=form,
                                possible_forms=[tag for _,tag in morphology],
                                agreement="numeral" if count else "governor",
                                span=lexical.span(group),noun=lexical.span(seq[:1])))
    return options


def lattice(text):
    if type(text) is not str or len(text)>256 or not text.isprintable():
        return []
    seq = lexical.tokens(text)
    if seq and seq[-1][0]=="?":
        seq.pop()
    if not 2<=len(seq)<=48:
        return []
    first,second = seq[0][0],seq[1][0]
    limit = limit_ref = None
    if first in ("время","длительность"):
        head,body,case = seq[:1],seq[1:],"gen.sg"
    else:
        if first=="сколько" and second in {"займут","займет","длится","длятся"}:
            verb = second
        elif first in {"уложится","уложатся"} and second=="ли":
            verb = first
            cuts = [i for i,t in enumerate(seq) if t[0]=="в"]
            if len(cuts)!=1:
                return []
            i = cuts[0]
            limit = lexical.duration(lexical.words(seq[i+1:]))
            if not limit:
                return []
            limit_ref = lexical.span(seq[i:])
            seq = seq[:i]
        else:
            return []
        case = "nom.pl" if verb in PLURAL else "nom.sg"
        head,body = seq[:2],seq[2:]
    if not body:
        return []
    bracketed = len(body)>3 and body[0][0]=="дважды" and body[1][0]=="(" and body[-1][0]==")"
    groups = [[]]
    for token in (body[2:-1] if bracketed else body):
        if token[0]=="и":
            groups.append([])
        else:
            groups[-1].append(token)
    if len(groups)>3 or not all(groups):
        return []
    # Plural agreement may be licensed by coordination alone.
    scopes = [2] if bracketed else [1,2] if len(groups)>1 and body[0][0]=="дважды" else [1]
    result = []
    for factor in scopes:
        options = []
        for i,group in enumerate(groups):
            if not bracketed and i==0 and factor==2:
                group = group[1:]
            if not group:
                return []
            target = "nom.sg" if case=="nom.pl" and len(groups)>1 else case
            variants = terms(group,target)
            if len(groups)==1 and case in {"nom.sg","nom.pl"}:
                variants = [v for v in variants if (v["count"]==1)==(case=="nom.sg")
                            or group[0][0]=="дважды"]
            options.append(variants)
        for combination in product(*options):
            tree = [factor,[[v["name"],v["count"]] for v in combination],limit]
            result.append(dict(tree=tree,terms=list(combination),head=lexical.span(head),
                               repeat=lexical.span(body[:1]) if factor==2 else None,limit=limit_ref))
    return result


def read(text):
    choices = lattice(text)
    if not choices:
        state = "unsupported"
    elif len(choices)>1:
        state = "ambiguous"
    elif any(t["count"] is None for t in choices[0]["terms"]):
        state = "missing_count"
    else:
        state = "unique"
    return dict(state=state,candidates=choices,selected=0 if state=="unique" else None)


def serve(function):
    allowed = {"skynet","skynet.targets","skynet.temporal","skynet.intents","skynet.knowledge",
               "skynet.kernel","skynet.kernel.language","skynet.civil"}
    if any(k.startswith("skynet") and k not in allowed for k in sys.modules):
        raise RuntimeError("unexpected dependency")
    sys.addaudithook(lexical.seal)
    batch = json.loads(sys.stdin.buffer.read())
    sys.stdout.buffer.write(json.dumps([function(x) for x in batch],ensure_ascii=False).encode())


if __name__=="__main__":
    serve(read)
