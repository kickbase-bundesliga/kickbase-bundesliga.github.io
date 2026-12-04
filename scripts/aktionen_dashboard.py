# Baut alle Dashboard-Dateien aus aktionen/<saison>/spieltag_NN.json + kader.json neu.
# Dateien fuer das Artifact "Bundesliga Punkte-Analyse" (Daten aus dem Workflow "Aktionen export").
# Aufruf: python bauen.py <roh-ordner> <ausgabe-ordner> <version>
import json, sys, os, glob
from collections import defaultdict, Counter
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts.aktionen_sammeln import ohne_stornos
ROH, OUT, V = sys.argv[1], sys.argv[2], sys.argv[3]
GRUPPEN = {4027: [4030], 4051: [4054], 4249: [4276, 4282], 4072: [4075, 4078, 4081, 4084, 4087],
           4375: [4378, 4381], 4246: [4273, 4279]}
kanon = {k: g for g, ks in GRUPPEN.items() for k in ks}
BONUS = {4264, 4267, 4270, 4237, 4333, 4336, 4339, 4330}
BEKANNT = json.load(open(os.path.join(os.path.dirname(__file__), "aktionen_bekannte_ids.json")))
POS = {1: "Torwart", 2: "Abwehr", 3: "Mittelfeld", 4: "Sturm"}
def phase(k, mt, hz):
    if mt is None or k in BONUS: return 0
    if hz == 1: return 1 if mt <= 15 else 2 if mt <= 30 else 3
    return 4 if mt <= 60 else 5 if mt <= 75 else 6
kader = json.load(open(os.path.join(ROH, "kader.json"))); stand = kader.pop("_stand")[:10]
kd = {s["i"]: (tid, s) for tid, l in kader.items() for s in l}
aktionen, einsaetze, spiele, sy, namen, unbekannt = [], [], [], {}, {}, Counter()
for f in sorted(glob.glob(os.path.join(ROH, "spieltag_*.json"))):
    tag = int(f[-7:-5]); d = json.load(open(f))
    for mi, s in sorted(d["spiele"].items(), key=lambda x: x[1]["dt"]):
        sy[str(s["t1"])], sy[str(s["t2"])] = s["t1sy"], s["t2sy"]
        spiele.append({"spieltag": tag, "spiel_id": mi, "heim": s["t1sy"], "gast": s["t2sy"],
                       "tore_heim": s["t1g"], "tore_gast": s["t2g"], "anstoss": s["dt"]})
    for pid, sp in d["spieler"].items():
        s = d["spiele"][sp["mi"]]; heim = sp["tid"] == str(s["t1"]); ev = sp.get("e", [])
        namen[pid] = (sp["n"], s["t1sy"] if heim else s["t2sy"], sp.get("pos"))
        einsaetze.append({"spieltag": tag, "spieler_id": pid, "team": s["t1sy"] if heim else s["t2sy"],
                          "gegner": s["t2sy"] if heim else s["t1sy"], "ort": "Heim" if heim else "Auswärts",
                          "gespielt": int(any(e[0] in (-8, -1) or e[0] > 0 for e in ev)), "punkte": sp["p"]})
        evs, _ = ohne_stornos([e for e in ev if e[0] > 0])
        summe = defaultdict(lambda: [0, 0])
        for eti, mt, p, hz in evs:
            k = kanon.get(eti, eti)
            if k not in BEKANNT: unbekannt[k] += 1
            x = summe[(k, phase(k, mt, hz))]; x[0] += 1; x[1] += p
        for (k, ph), (n, p) in sorted(summe.items()):
            aktionen.append([tag, int(pid), k, ph, n, p])
spieler = []
for pid, (n, team, pos) in namen.items():
    r = {"spieler_id": pid, "spieler": n, "team": team, "position": POS.get(pos, ""), "marktwert": None, "marktwert_stand": stand}
    if pid in kd:
        tid, s = kd[pid]; r["team"] = sy.get(tid, team); r["position"] = POS.get(s.get("pos"), r["position"])
        if s.get("mv") is not None: r["marktwert"] = s["mv"]
    spieler.append(r)
spieler.sort(key=lambda r: (r["spieler"].lower(), r["spieler_id"]))
mw = {r["spieler_id"]: r["marktwert"] for r in spieler}
for e in einsaetze: e["marktwert"], e["marktwert_stand"] = mw.get(e["spieler_id"]), stand
w = lambda n, o: json.dump(o, open(os.path.join(OUT, n), "w"), ensure_ascii=False, separators=(",", ":"))
with open(os.path.join(OUT, "aktionen_v%s.csv" % V), "w", newline="") as fh:
    fh.write("spieltag,spieler_id,aktion_id,phase,anzahl,punkte\r\n")
    for r in aktionen: fh.write(",".join(map(str, r)) + "\r\n")
w("einsaetze_v%s.json" % V, einsaetze); w("spiele_v%s.json" % V, spiele); w("spieler_v%s.json" % V, spieler)
print("Spieltage", sorted({s["spieltag"] for s in spiele}), "Spiele", len(spiele), "Einsaetze", len(einsaetze),
      "Aktionszeilen", len(aktionen), "Spieler", len(spieler), "Stand", stand, "unbekannt", dict(unbekannt),
      Counter(r["position"] for r in spieler))
