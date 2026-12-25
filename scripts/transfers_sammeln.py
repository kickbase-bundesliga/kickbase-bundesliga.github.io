"""Transfers je Liga aus dem Kickbase-Aktivitaetsfeed sammeln (einmal pro Nacht).

Aufruf:  python scripts/transfers_sammeln.py kbl [--pruefen]

- Je Liga des Systems EINE Abfrage /leagues/<id>/activitiesFeed (max 500 Eintraege, bei Bedarf eine
  zweite Seite). Bei 24 KBL-Ligen also rund 25 Abfragen pro Lauf.
- Gestartet wird je Liga erst mit dem Liga-Reset fuer die neue Saison: Kickbase schreibt beim Reset
  einen Feed-Eintrag vom Typ 23 (Liga-Einstellungen mit Startbudget). Gespeichert werden nur
  Transfers NACH diesem Zeitpunkt. Ligen ohne erkannten Reset werden uebersprungen.
- Kickbase haelt den Feed nur etwa 2-3 Wochen. Faellt ein Lauf aus, holt der naechste nach.
- Ergebnis: league_systems/<system>/transfers/<Saison>.json
    {"saison", "stand", "ligen": {liga_id: {"name", "reset", "zuletzt"}},
     "transfers": {feed_id: {"l": Liga, "dt", "pi", "pn", "tid", "trp", "von", "an"}}}
  "von"/"an" = Managername oder null (= Kickbase-Markt).

Config (config/<system>.json):  "transfers": {"automatik": true, "ab_saison": "2027A", "reset_ab": "2026-12-21"}
  reset_ab: aeltere Reset-Eintraege (Vorsaison) werden ignoriert.
"""
import argparse
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import utils  # noqa: E402
from scripts.spieltag_extras import Api, ligen_des_systems, lade_json, schreibe_json  # noqa: E402

TYP_TRANSFER = 15
TYP_RESET = 23


def jetzt_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def feed_holen(api, lid, bis_dt):
    """Feed-Eintraege neuester zuerst, bis ein Eintrag aelter als bis_dt ist (hoechstens 4 Seiten)."""
    alle = []
    for seite in range(4):
        antwort = api.get("/leagues/%s/activitiesFeed?start=%d&max=500" % (lid, seite * 500))
        if not isinstance(antwort, dict) or antwort.get("_fehler"):
            return alle, antwort.get("_fehler") if isinstance(antwort, dict) else "?"
        teil = antwort.get("af") or []
        alle += teil
        if len(teil) < 500 or not teil or (bis_dt and min(a.get("dt") or "" for a in teil) < bis_dt):
            break
    return alle, None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("system")
    p.add_argument("--pruefen", action="store_true", help="nur anzeigen, nichts speichern")
    a = p.parse_args()
    system = a.system
    config = lade_json("config/%s.json" % system, {})
    tc = config.get("transfers") or {}
    if not tc.get("automatik"):
        print("%s: Transfers nicht eingeschaltet (config transfers.automatik)." % system.upper())
        return
    saison = config["seasons"][0]["name"]
    if tc.get("ab_saison") and saison < tc["ab_saison"]:
        print("%s %s: Transfers erst ab %s." % (system.upper(), saison, tc["ab_saison"]))
        return
    reset_ab = tc.get("reset_ab", "2000-01-01")

    pfad = os.path.join("league_systems", system, "transfers", saison + ".json")
    daten = lade_json(pfad, {"saison": saison, "ligen": {}, "transfers": {}})
    api = Api(system)
    ligen = ligen_des_systems(api, system, config)
    print("%s %s: %d Ligen" % (system.upper(), saison, len(ligen)))

    neu_gesamt = 0
    for lid, name in ligen:
        info = daten["ligen"].setdefault(lid, {"name": name, "reset": None, "zuletzt": None})
        info["name"] = name
        feed, fehler = feed_holen(api, lid, info.get("zuletzt") or info.get("reset"))
        if fehler:
            print("  ⚠ %s: Feed nicht abrufbar (%s)" % (name, fehler))
            continue
        resets = sorted(x["dt"] for x in feed if x.get("t") == TYP_RESET and (x.get("dt") or "") >= reset_ab)
        if resets and resets[-1] != info.get("reset"):
            if info.get("reset"):
                # erneuter Reset: alles davor in dieser Liga verwerfen
                daten["transfers"] = {k: v for k, v in daten["transfers"].items()
                                      if not (v.get("lid") == lid and v["dt"] <= resets[-1])}
                print("  ↺ %s: erneuter Reset %s" % (name, resets[-1]))
            info["reset"] = resets[-1]
        if not info.get("reset"):
            print("  · %s: noch kein Reset erkannt - wartet" % name)
            continue
        neu = 0
        for x in feed:
            if x.get("t") != TYP_TRANSFER or (x.get("dt") or "") <= info["reset"]:
                continue
            fid = str(x.get("i") or "%s|%s|%s" % (lid, x.get("dt"), (x.get("data") or {}).get("pi")))
            if fid in daten["transfers"]:
                continue
            d = x.get("data") or {}
            daten["transfers"][fid] = {"lid": lid, "l": name, "dt": x["dt"], "pi": str(d.get("pi") or ""),
                                       "pn": d.get("pn"), "tid": str(d.get("tid") or ""), "trp": d.get("trp"),
                                       "von": d.get("slr"), "an": d.get("byr")}
            neu += 1
        info["zuletzt"] = max([v["dt"] for v in daten["transfers"].values() if v.get("lid") == lid] or [info["reset"]])
        neu_gesamt += neu
        print("  ✓ %s: Reset %s, %d neue Transfers" % (name, info["reset"][:16].replace("T", " "), neu))

    daten["stand"] = jetzt_iso()
    print("Neue Transfers: %d, gesamt: %d, Abfragen: %d" % (neu_gesamt, len(daten["transfers"]), api.anfragen))
    if not a.pruefen:
        schreibe_json(pfad, daten)


if __name__ == "__main__":
    main()
