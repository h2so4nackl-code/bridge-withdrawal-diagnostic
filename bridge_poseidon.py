"""Small, public-data-only Poseidon BN254 reference for Bridge v0.10.0.

Uses the unoptimized Grain/Cauchy construction and variable-length
sponge of the pinned pse-poseidon release. Never use as a secret-key
implementation: Python big integer operations are not constant-time.
"""
from functools import lru_cache

from tracker import require

FR = 21888242871839275222246405745257275088548364400416034343698204186575808495617
TAPS=(0,13,23,38,51,62)


@lru_cache(maxsize=1)
def parameters():
    profile=((1,2),(0,4),(254,12),(3,12),(8,10),(57,10),((1<<30)-1,30))
    s=[int(bit) for value,width in profile for bit in f"{value:0{width}b}"]
    def step():
        new=0
        for i in TAPS:
            new^=s[i]
        s.pop(0)
        s.append(new)
        return new
    def sample():
        n=0
        for _ in range(254):
            while not step():
                step()
            n=(n<<1)|step()
        return n
    for _ in range(160):
        step()
    constants=[]
    for _ in range(65):
        row=[]
        while len(row)<3:
            n=sample()
            if n<FR:
                row.append(n)
        constants.append(tuple(row))
    x=[sample()%FR for _ in range(3)]
    y=[sample()%FR for _ in range(3)]
    mds=tuple(tuple(pow((a+b)%FR,-1,FR) for b in y) for a in x)
    return tuple(constants),mds


def permute(state):
    constants,mds=parameters()
    for i,c in enumerate(constants):
        v=[(a+b)%FR for a,b in zip(state,c)]
        for j in range(3 if i<4 or i>=61 else 1):
            v[j]=pow(v[j],5,FR)
        state=[sum(a*b for a,b in zip(row,v))%FR for row in mds]
    return state


def hash_fields(fields):
    values=list(fields)
    require(0<=len(values)<=32 and all(type(x) is int and 0<=x<FR for x in values),
            "invalid Poseidon field input")
    values.append(1)
    if len(values)%2:
        values.append(0)
    state=[1<<64,0,0]
    for i in range(0,len(values),2):
        state=permute([state[0],(state[1]+values[i])%FR,(state[2]+values[i+1])%FR])
    return state[1]


def hash_bytes(raw):
    require(isinstance(raw,bytes) and len(raw)<=96,"unsupported Poseidon byte input")
    return hash_fields(int.from_bytes(raw[i:i+31],"little") for i in range(0,len(raw),31)).to_bytes(32,"little")


def dense_root(leaves):
    require(1<=len(leaves)<=256 and all(isinstance(x,bytes) and len(x)==32 for x in leaves),
            "unsupported Circuit 4 event-tree size")
    width=1<<(len(leaves)-1).bit_length()
    level=list(leaves)+[bytes(32)]*(width-len(leaves))
    while len(level)>1:
        level=[hash_bytes(level[i]+level[i+1]) for i in range(0,len(level),2)]
    return level[0]
