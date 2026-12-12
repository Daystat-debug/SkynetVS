"""Shadow-only construction of an additive duration witness, without groups()."""
from .observation import scan, SET
from .learning import learned_heads
from .witness import SumProof


def build(obs, model):
    try:
        atoms = scan(obs.text,obs.catalog)
    except ValueError:
        return None
    leaves = tuple((i-1,i) for i,a in enumerate(atoms) if i and a.kind=="unit"
                   and atoms[i-1].kind=="number")
    args = {i:("duration",(atoms[i].values[0]*atoms[j].values[0],),j+1) for i,j in leaves}
    heads = [(score,k) for k,label,score in learned_heads(model,atoms,args) if label==SET]
    if not leaves or not heads:
        return None
    _,h = max(heads)
    return SumProof(h,leaves,sum(v[1][0] for v in args.values()))
