import ctypes, os, sys, time
import numpy as np, psutil
import speechpad.engine.asr as A
from speechpad.engine.media import decode
kind = sys.argv[1]
if kind == "copied": A.Recognizer._mapped_encoder = staticmethod(lambda *_: None)
p = psutil.Process()
class WS(ctypes.Structure): _fields_ = [("address", ctypes.c_void_p), ("flags", ctypes.c_size_t)]
def show(t):
    m = p.memory_info(); maps = {}
    for x in p.memory_maps(grouped=True):
        if "encoder" in x.path: maps[x.path[-30:]] = x.rss >> 20
    print(f"PROBE {kind} {t}: rss {m.rss>>20} private(commit) {m.private>>20} uss {p.memory_full_info().uss>>20} mapped files {maps}", flush=True)
s = np.concatenate(list(decode("speechpad/assets/sample.ogg")))[:12*16000]
r = A.Recognizer("models", "cpu", 4, kind == "lite"); show("loaded")
t = [];
for _ in range(4): a = time.time(); r.recognize(s, "auto", True); t.append(round(time.time()-a, 2))
print("PROBE seconds for 12 s:", t); show("used")
k = ctypes.WinDLL("kernel32"); k.GetCurrentProcess.restype = ctypes.c_void_p
psapi = ctypes.WinDLL("psapi"); psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]; psapi.EmptyWorkingSet(k.GetCurrentProcess()); show("after Windows took the pages")
