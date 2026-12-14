"""Read-once Boolean expressions over differing bits. No curriculum or target catalogue."""
from itertools import product
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import cognitive_language as language
from cognitive_core import digest

OPS = {"&":int.__and__,"|":int.__or__,"^":int.__xor__}
BITS = [sum(1<<k for k in range(64) if k>>i & 1) for i in range(6)]


def check(ok):
    if not ok:
        raise ValueError("invalid expression or reference")


def inspect(tree,bank):
    """Return truth vector, support mask, direct dependencies and local leaf count."""
    if type(tree)==int:
        check(0<=tree<6)
        return BITS[tree],1<<tree,[],1
    if isinstance(tree,str):
        check(tree in bank)
        value,mask = bank[tree]
        return value,mask,[tree],1
    check(type(tree)==list and len(tree)==3 and tree[0] in OPS)
    op,a,b = tree
    x,m,u,i = inspect(a,bank)
    y,n,v,j = inspect(b,bank)
    check(not m&n)
    return OPS[op](x,y),m|n,u+v,i+j


def resolve(records):
    bank = {}
    for card in records:
        check(set(card)=={"name","source","tree","value","deps","id"})
        uid = card["id"]
        check(uid==digest({k:v for k,v in card.items() if k!="id"}) and uid not in bank)
        value,mask,deps,_ = inspect(card["tree"],bank)
        check(card["value"]==value and card["deps"]==deps)
        bank[uid] = value,mask
    return bank


def record(name,source,tree,records):
    value,_,deps,_ = inspect(tree,resolve(records))
    r = dict(name=name,source=source,tree=tree,value=value,deps=deps)
    return dict(r,id=digest(r))


def synthesize(records,width,cap):
    """Dynamic programming by local size. Keep the first shortest proof of each function."""
    check(1<=width<=cap<=6)
    bank = resolve(records)
    levels = [[] for _ in range(width+1)]
    found = {}
    attempts = 0

    def add(size,value,mask,tree):
        if value not in found:
            found[value] = tree
            levels[size].append((value,mask,tree))

    for atom in [*range(6),*bank]:
        value,mask,_,_ = inspect(atom,bank)
        if mask.bit_count()<=cap:
            add(1,value,mask,atom)
    for size in range(2,width+1):
        for i in range(1,size//2+1):
            j = size-i
            for (x,m,a),(y,n,b) in product(levels[i],levels[j]):
                if (i==j and x>=y) or m&n or (m|n).bit_count()>cap:
                    continue
                for op,combine in OPS.items():
                    attempts += 1
                    add(size,combine(x,y),m|n,[op,a,b])
    return found,dict(combinations=attempts,functions=len(found),levels=list(map(len,levels[1:])))


if __name__=="__main__":
    language.serve(lambda req:synthesize(**req))
