"""Alte Discord-Marktwertlisten (Excel "Spielerliste (...).xlsx") in den Gesamtmarktwert-Verlauf uebernehmen.

    python scripts/marktwerte_altlisten.py <Ordner mit den .xlsx-Dateien>

Jede Datei hat vier Blaetter (Bundesliga, 2. Bundesliga, La Liga, Frauen Bundesliga) mit den Spalten
Vorname, Nachname, Mannschaft, Position, Marktwert, Marktwertveraenderung, ...
Das Datum ist das Erstellungsdatum in den Datei-Eigenschaften (die Listen wurden frueh morgens erzeugt);
der Dateiname taugt nicht (Download-Zeitstempel). Je Tag zaehlt die erste Datei.

Geschrieben wird marktwerte/<liga>/verlauf_alt.json:
    {"quelle": ..., "tage": [[Datum, Summe, Anzahl], ...], "vereine": {Datum: {Mannschaft: [Summe, Anzahl]}}}
Vorhandene Tage bleiben erhalten, neue kommen dazu. Tage, an denen eine Liga noch nicht alle Vereine der
Saison enthaelt (Anfang Juli baut Kickbase die neue Saison nach und nach auf, Auf-/Absteiger fehlen oder
stehen noch drin), werden fuer diese Liga weggelassen: die Liga beginnt am ersten Tag, ab dem die
Vereinsmenge dauerhaft der des letzten gelesenen Tags entspricht. Nur Tage vor der ersten eigenen Tagesdatei werden
von build_site.py angezeigt. Zur Kontrolle wird geprueft, ob Marktwert minus Marktwertveraenderung die
Summe der Vortagesdatei ergibt (Abweichungen gibt es z. B. bei Transfers, wenn Spieler dazukommen).
Braucht openpyxl (pip install openpyxl).
"""
import glob
import json
import os
import sys

import openpyxl

BLAETTER = {"Bundesliga": "bundesliga", "2. Bundesliga": "2-bundesliga", "La Liga": "la-liga",
            "Frauen Bundesliga": "frauen-bundesliga"}
QUELLE = ("Fruehere Discord-Marktwertlisten (Excel 'Spielerliste', ein Abruf je Tag frueh morgens); "
          "Datum = Erstellungsdatum der Datei. Summe aller Marktwerte und Anzahl Spieler, gesamt und je Verein.")


def datei_lesen(pfad):
    wb = openpyxl.load_workbook(pfad, read_only=True, data_only=True)
    erstellt = wb.properties.created
    daten = {}
    for blatt, ordner in BLAETTER.items():
        if blatt not in wb.sheetnames:
            continue
        summe = diff = n = 0
        vereine = {}
        for z in wb[blatt].iter_rows(min_row=2, values_only=True):
            if not z or z[4] is None:
                continue
            mw = int(z[4])
            summe += mw
            diff += int(z[5] or 0)
            n += 1
            v = vereine.setdefault(str(z[2] or ""), [0, 0])
            v[0] += mw
            v[1] += 1
        daten[ordner] = {"summe": summe, "diff": diff, "n": n, "vereine": vereine}
    wb.close()
    return erstellt, daten


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    tage = {}
    for pfad in sorted(glob.glob(os.path.join(sys.argv[1], "*.xlsx"))):
        erstellt, daten = datei_lesen(pfad)
        if erstellt is None:
            print("⚠️  ohne Erstellungsdatum:", os.path.basename(pfad))
            continue
        tag = erstellt.date().isoformat()
        if tag in tage and tage[tag][0] <= erstellt:
            continue
        tage[tag] = (erstellt, daten)
    print("%d Tage gelesen: %s bis %s" % (len(tage), min(tage), max(tage)))
    for ordner in BLAETTER.values():
        pfad = os.path.join("marktwerte", ordner, "verlauf_alt.json")
        alt = {"tage": [], "vereine": {}}
        if os.path.exists(pfad):
            with open(pfad, encoding="utf-8") as f:
                alt = json.load(f)
        reihe = {r[0]: r for r in alt.get("tage", [])}
        vereine = dict(alt.get("vereine") or {})
        # erster Tag mit dauerhaft vollstaendiger Vereinsmenge
        mit = [t for t in sorted(tage) if tage[t][1].get(ordner)]
        ziel = set(tage[mit[-1]][1][ordner]["vereine"]) if mit else set()
        ab = None
        for t in reversed(mit):
            if set(tage[t][1][ordner]["vereine"]) != ziel:
                break
            ab = t
        weg = [t for t in mit if ab and t < ab]
        if weg:
            print("%-18s unvollstaendig (Vereine fehlen/zu viel) bis %s - weggelassen: %d Tage" % (ordner, weg[-1], len(weg)))
        for t in weg:
            reihe.pop(t, None)
            vereine.pop(t, None)
        for tag, (_, daten) in tage.items():
            d = daten.get(ordner)
            if d and tag not in weg:
                reihe[tag] = [tag, d["summe"], d["n"]]
                vereine[tag] = d["vereine"]
        # Kontrolle der Tageskette
        auffaellig = []
        vor = None
        for tag in sorted(reihe):
            d = tage.get(tag, (None, {}))[1].get(ordner)
            if vor and d and abs((d["summe"] - d["diff"]) - reihe[vor][1]) > 0.003 * reihe[vor][1]:
                auffaellig.append(tag)
            vor = tag
        neu = {"quelle": QUELLE, "tage": [reihe[t] for t in sorted(reihe)],
               "vereine": {t: vereine[t] for t in sorted(vereine)}}
        with open(pfad, "w", encoding="utf-8") as f:
            json.dump(neu, f, ensure_ascii=False, indent=1)
        print("%-18s %d Tage (%s bis %s)%s" % (ordner, len(neu["tage"]), neu["tage"][0][0], neu["tage"][-1][0],
              ", Kette auffaellig an: " + ", ".join(auffaellig) if auffaellig else ""))


if __name__ == "__main__":
    main()
