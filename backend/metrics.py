"""In-process latency figures for the last requests. Durations and counts only, never questions or contract text."""
import threading
from collections import deque

WINDOW=2000
_lock=threading.Lock(); _times:dict[str,deque[float]]={}; _counts:dict[tuple[str,str],int]={}

def record(name,seconds,outcome):
    with _lock:
        _times.setdefault(name,deque(maxlen=WINDOW)).append(seconds)
        key=(name,outcome); _counts[key]=_counts.get(key,0)+1

def summary():
    with _lock:
        times={k:sorted(v) for k,v in _times.items()}; counts=dict(_counts)
    at=lambda v,p:round(1000*v[min(len(v)-1,int(p*len(v)))],2)
    return {name:{'recent':len(v),'p50_ms':at(v,.5),'p95_ms':at(v,.95),'p99_ms':at(v,.99),'outcomes':{o:c for (n,o),c in sorted(counts.items()) if n==name}} for name,v in times.items()}

def reset():
    with _lock:_times.clear(); _counts.clear()
