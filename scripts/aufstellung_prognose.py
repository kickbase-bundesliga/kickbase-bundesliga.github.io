# Aufstellungs-Prognose (Formgewichtung + Realposition). Nutzt die Dateien der Punkte-Analyse (lokal gebaut, nicht im Repo).
# Prognose mit Formgewichtung:
#  - Spieler-Basis: letzte 5 Spieltage doppelt (unabhaengig von Heim/Auswaerts)
#  - Ort-Faktoren (Gegner laesst zu / Team im Ort): letzte 3 Spiele im jeweiligen Ort doppelt
import json, csv, collections, sys
import numpy as np
from scipy.optimize import milp, LinearConstraint, Bounds
cfg = json.loads(sys.argv[1])
A = cfg.get("daten", "/home/claude/akt/out9/")
V = cfg.get("v", "9")
ein = json.load(open(A + "einsaetze_v%s.json" % V))
sp = {r["spieler_id"]: r for r in json.load(open(A + "spieler_v%s.json" % V))}
start = {(int(r[0]), r[1]) for r in csv.reader(open(A + "aktionen_v%s.csv" % V)) if r[2] == "4237"}
if cfg.get("mw_datei"):
    mo = {r["Spieler-ID"]: int(r["Marktwert"]) for r in csv.DictReader(open(cfg["mw_datei"]), delimiter=";")}
    for pid, r in sp.items():
        if pid in mo: r["marktwert"] = mo[pid]
SPIELE = [tuple(x) for x in cfg["spiele"]] if cfg.get("spiele") else [("HSV","S04"),("SCP","ELV"),("KOE","RBL"),("VFB","FCU"),("BVB","FCA"),("BMG","SGE"),("M05","SCF"),("TSG","FCB"),("SVW","B04")]
_s11 = cfg.get("startelf", "/home/claude/aufstellung/startelf13.json")
S11 = json.load(open(_s11)) if _s11 else None
geg, ort = {}, {}
for h, g in SPIELE: geg[h], geg[g], ort[h], ort[g] = g, h, "Heim", "Auswärts"
flip = {"Heim": "Auswärts", "Auswärts": "Heim"}
P = ["Torwart", "Abwehr", "Mittelfeld", "Sturm"]
LETZTER = max(e["spieltag"] for e in ein)
# --- Realposition: Kickbase vergibt Zu-null-, Tor-, Vorlage- und Vorvorlage-Bonus je nach Position im Spiel.
# Liegen >= 80 % der Einsatzzeit (Startelf ~90 Min., Joker ~30 Min.) in Spielen mit Bonus einer anderen Position
# als der App-Position, rechnet die Prognose die Matchup-Faktoren mit dieser Realposition; die Punkte werden
# auf die Wertung der App-Position umgerechnet (z. B. Zu null als Stuermer statt als Verteidiger).
MARKER = {4330: "Torwart", 4333: "Abwehr", 4336: "Mittelfeld", 4339: "Sturm",
          4291: "Abwehr", 4288: "Mittelfeld", 4294: "Sturm",
          4297: "Torwart", 4300: "Abwehr", 4303: "Mittelfeld", 4306: "Sturm",
          4312: "Abwehr", 4315: "Mittelfeld", 4318: "Sturm"}
GRUPPE = {}
for g in ({"Torwart": 4330, "Abwehr": 4333, "Mittelfeld": 4336, "Sturm": 4339},
          {"Abwehr": 4291, "Mittelfeld": 4288, "Sturm": 4294},
          {"Torwart": 4297, "Abwehr": 4300, "Mittelfeld": 4303, "Sturm": 4306},
          {"Abwehr": 4312, "Mittelfeld": 4315, "Sturm": 4318}):
    for p_, i_ in g.items(): GRUPPE[i_] = g
_akt = [r for r in csv.reader(open(A + "aktionen_v%s.csv" % V))][1:]
_pp = collections.defaultdict(list)
for r in _akt:
    if int(r[2]) in MARKER: _pp[int(r[2])].append(int(r[5]) / int(r[4]))
WERT = {i_: sum(v) / len(v) for i_, v in _pp.items()}
_mark = collections.defaultdict(dict)       # pid -> {spieltag: position}
_bon = collections.defaultdict(list)        # (pid, spieltag) -> [(id, anzahl, punkte)]
_joker = {(int(r[0]), r[1]) for r in _akt if r[2] == "4393"}
for r in _akt:
    i_ = int(r[2])
    if i_ in MARKER:
        _mark[r[1]][int(r[0])] = MARKER[i_]
        _bon[(r[1], int(r[0]))].append((i_, int(r[4]), int(r[5])))
REAL = {}
for pid_, tage_ in _mark.items():
    app = sp.get(pid_, {}).get("position")
    if not app or len(tage_) < 2: continue
    minuten = collections.Counter()
    for t_, p_ in tage_.items():
        minuten[p_] += 30 if (t_, pid_) in _joker else 90
    q, m = minuten.most_common(1)[0]
    if q != app and m / sum(minuten.values()) >= 0.8:
        REAL[pid_] = q
def umgerechnet(pid_, tag_, punkte_):
    """Punkte eines Spiels so, als haette der Spieler mit seiner App-Position gepunktet."""
    app = sp[pid_]["position"]
    for i_, n_, p_ in _bon.get((pid_, tag_), []):
        ziel = GRUPPE[i_].get(app)
        if ziel and ziel in WERT: punkte_ += n_ * WERT[ziel] - p_
    return punkte_
pos_eff = lambda pid_: REAL.get(pid_) or sp.get(pid_, {}).get("position")
FORM_N, FORM_W, ORT_N, ORT_W = cfg.get("form_n", 5), cfg.get("form_w", 2.0), cfg.get("ort_n", 3), cfg.get("ort_w", 2.0)
# Punkte je (Team, Spieltag, Position): eigene und zugelassene; Ort je (Team, Spieltag)
eig = collections.defaultdict(float); zug = collections.defaultdict(float); orte = {}
for e in ein:
    orte[(e["team"], e["spieltag"])] = e["ort"]
    if not e["gespielt"]: continue
    p = pos_eff(e["spieler_id"])
    eig[(e["team"], e["spieltag"], p)] += e["punkte"]
    zug[(e["gegner"], e["spieltag"], p)] += e["punkte"]
teams = {t for t, _ in orte}
def schnitt(d, t, p, o=None, gew=False):
    tage = sorted(s for (tt, s), oo in orte.items() if tt == t and (o is None or (oo if d is eig else oo) == o))
    if not tage: return 0
    w = [ORT_W if gew and i >= len(tage) - ORT_N else 1.0 for i in range(len(tage))]
    return sum(d[(t, s, p)] * x for s, x in zip(tage, w)) / sum(w)
# fuer zugelassene Punkte ist der Ort der des Teams selbst (orte[(t, s)])
liga = {p: np.mean([schnitt(eig, t, p) for t in teams]) for p in P}
liga_o = {(p, o): np.mean([schnitt(eig, t, p, o) for t in teams]) for p in P for o in ("Heim", "Auswärts")}
def gegner_faktor(t, p, o):   # o = Ort des Gegners t
    return 0.5 * schnitt(zug, t, p) / liga[p] + 0.5 * schnitt(zug, t, p, o, True) / liga_o[(p, o)]
def team_faktor(t, p, o):
    g = schnitt(eig, t, p)
    return 0.5 + 0.5 * schnitt(eig, t, p, o, True) / g if g else 1
je = collections.defaultdict(list)
for e in ein: je[e["spieler_id"]].append(e)
kand = []
for pid, es in je.items():
    s = sp.get(pid)
    if not s or s["team"] not in geg or not s.get("marktwert") or s["spieler"] in cfg.get("aus", []): continue
    if cfg.get("teams") and s["team"] not in cfg["teams"]: continue
    if s["team"] in cfg.get("gesperrt", []): continue
    gest = sorted([e for e in es if (e["spieltag"], pid) in start], key=lambda e: e["spieltag"])
    if not gest: continue
    if S11 is not None:
        if s["spieler"] not in S11.get(s["team"], []): continue
    elif (gest[-1]["spieltag"] < LETZTER - 1) or len(gest) < 3: continue   # ohne Startelf-Prognose: zuletzt Startelf, mind. 3 Starts
    w = [FORM_W if e["spieltag"] > LETZTER - FORM_N else 1.0 for e in gest]
    real = REAL.get(pid)
    pkt = [umgerechnet(pid, e["spieltag"], e["punkte"]) if real else e["punkte"] for e in gest]
    basis = sum(p_ * x for p_, x in zip(pkt, w)) / sum(w)
    if len(gest) < 4:
        prior = {"Torwart": 110, "Abwehr": 85, "Mittelfeld": 90, "Sturm": 95}[s["position"]]
        basis = (basis * len(gest) + prior * (4 - len(gest))) / 4
    t, p, o = s["team"], s["position"], ort[s["team"]]
    pm = real or p   # Matchup-Position
    fg, ft = gegner_faktor(geg[t], pm, flip[o]), team_faktor(t, pm, o)
    kand.append(dict(id=pid, n=s["spieler"], team=t, pos=p, mw=s["marktwert"], basis=basis, gegner=geg[t], ort=o,
                     fg=fg, ft=ft, erw=basis * (0.65 + 0.35 * fg) * ft, starts=len(gest), einsaetze=len(es), real=real))
def loese():
    K = kand; N = len(K); e = np.array([k["erw"] for k in K]); cap = cfg.get("captain", False); best = None
    for d, m, st in cfg["form"]:
        c = -np.concatenate([e, e if cap else np.zeros(N)])
        row = lambda a, b=None: np.concatenate([a, b if b is not None else np.zeros(N)])
        A_ = [row(np.array([k["mw"] for k in K]))]; lo = [0]; hi = [cfg["budget"]]
        for p, x in zip(P, (1, d, m, st)):
            A_.append(row(np.array([1.0 if k["pos"] == p else 0 for k in K]))); lo.append(x); hi.append(x)
        if cfg.get("max_verein"):
            for tm in {k["team"] for k in K}:
                A_.append(row(np.array([1.0 if k["team"] == tm else 0 for k in K]))); lo.append(0); hi.append(cfg["max_verein"])
        if cap:
            A_.append(row(np.zeros(N), np.ones(N))); lo.append(1); hi.append(1)
            for i in range(N):
                v = np.zeros(2 * N); v[i] = -1; v[N + i] = 1; A_.append(v); lo.append(-1); hi.append(0)
        r = milp(c, constraints=LinearConstraint(np.array(A_), lo, hi), integrality=np.ones(2 * N), bounds=Bounds(0, 1))
        if not r.success: continue
        wahl = [K[i] for i in range(N) if r.x[i] > 0.5]
        if not best or -r.fun > best[0]: best = (-r.fun, (d, m, st), wahl)
    return best
if cfg.get("nur"):
    for q in cfg["nur"]:
        for k in kand:
            if k["n"] == q: print("%-14s %s Ø %4.0f fg %.2f ft %.2f -> %4.0f%s" % (k["n"], k["team"], k["basis"], k["fg"], k["ft"], k["erw"], ("  [spielt real: %s]" % k["real"]) if k["real"] else ""))
    sys.exit()
wert, form, wahl = loese()
print("Formation %d-%d-%d  Prognose %.0f  MW %.1f Mio" % (*form, wert, sum(k["mw"] for k in wahl) / 1e6))
o_ = {p: i for i, p in enumerate(P)}
for k in sorted(wahl, key=lambda k: (o_[k["pos"]], -k["erw"])):
    print("%-10s %-16s %s %s %s MW %5.1f Ø %4.0f Gegner %.2f Team-Ort %.2f -> %4.0f  Starts %d/%d" % (k["pos"], k["n"], k["team"], "vs" if k["ort"]=="Heim" else "@ ", k["gegner"], k["mw"]/1e6, k["basis"], k["fg"], k["ft"], k["erw"], k["starts"], k["einsaetze"]) + (("  [spielt real: %s]" % k["real"]) if k["real"] else ""))
