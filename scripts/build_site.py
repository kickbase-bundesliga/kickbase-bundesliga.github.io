"""
Erzeugt die Webseite aus der lokalen Datenbank.

    python scripts/build_site.py            -> baut docs/ (alle Ligasysteme)
    python scripts/build_site.py kbl        -> nur KBL

Ergebnis: Ordner docs/ mit index.html und data/*.json. Den Ordner kann man direkt
online veroeffentlichen (macht der GitHub-Workflow "Webseite" automatisch)
oder lokal ansehen mit:  python -m http.server -d docs  ->  http://localhost:8000
"""
import json
import os
import shutil
import sys
from datetime import datetime

sys.path.append("./")
from scripts import utils

try:
    SYSTEMS = utils.alle_systeme()      # alle config/<system>.json
except Exception:
    SYSTEMS = ["kbl", "kwbl"]
OUT_DIR = "docs"
TEMPLATE = "website/index.html"
CUP_ROUNDS = [0, 2, 4, 8, 16, 32]


# ---------------------------------------------------------------------------
# Helfer
# ---------------------------------------------------------------------------

def short_league(name):
    """'KBL - Liga 4A' -> 'Liga 4A'"""
    if not name:
        return None
    return name.split(" - ", 1)[1] if " - " in name else name


def load_live_draw(system):
    """league_systems/<system>/cup/live_auslosung.json (von pokal.py) oder None."""
    path = f"league_systems/{system}/cup/live_auslosung.json"
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf8") as fp:
        return json.load(fp)


def load_cups(system):
    cups = {}
    folder = f"league_systems/{system}/cup"
    prefix = f"{system.upper()}Cup_Database_"
    if not os.path.isdir(folder):
        return cups
    for fn in os.listdir(folder):
        if fn.startswith(prefix) and fn.endswith(".json") and "_backup_" not in fn:
            season = fn[len(prefix):-5]
            with open(os.path.join(folder, fn), encoding="utf8") as fp:
                cups[season] = json.load(fp)
    return cups


def normalize_results(results):
    """Ergebnisse sind meist [[[id,p],[id,p]], ...]; in einer Datei fehlt eine Ebene."""
    if not results:
        return []
    if results and isinstance(results[0], list) and results[0] and not isinstance(results[0][0], list):
        return [results]
    return results


def cup_round_reached(cup, manager_id):
    """Wie kbl_score.get_cup_round: 0 = Sieger, 2 = Finale verloren, ... 32 = frueh raus/nicht dabei."""
    try:
        for rnd, val in [("2", 0), ("4", 2), ("8", 4), ("16", 8), ("32", 16)]:
            if manager_id in cup[rnd]["Winners"]:
                return val
    except (KeyError, TypeError):
        pass
    return 32


def league_score(place, league, config):
    # bewusst identisch zu kbl_score.calculate_score (nur Ligen aus der Config zaehlen)
    if place is None:
        return 0
    if place == 18:
        place = 17
    for lc in config["leagues"]:
        if league in lc["names"]:
            scores = lc.get("kbl_score", [])
            return scores[place - 1] if 1 <= place <= len(scores) else 0
    # Ligen frueherer Saisons (config "alte_ligen": Name -> Ebene) zaehlen wie ihre Ebene
    alt = (config.get("alte_ligen") or {}).get(league)
    if alt is not None:
        for lc in config["leagues"]:
            if int(lc["level"]) == int(alt):
                scores = lc.get("kbl_score", [])
                return scores[place - 1] if 1 <= place <= len(scores) else 0
    return 0


def cup_score(cup_round, config):
    scores = config.get("cup_scores", [])
    if cup_round in CUP_ROUNDS:
        i = CUP_ROUNDS.index(cup_round)
        if i < len(scores):
            return scores[i]
    return 0


# ---------------------------------------------------------------------------
# Pokal-Anmeldung und Rundenplan (scripts/pokal_auto.py)
# ---------------------------------------------------------------------------

def _pokal_datei(system, art, saison):
    p = f"league_systems/{system}/cup/{system.upper()}Cup_{art}_{saison}.json"
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf8") as fp:
        return json.load(fp)


def pokal_plan(system, saison):
    plan = _pokal_datei(system, "Plan", saison)
    if not plan:
        return None
    return [{"size": r["groesse"], "md": r["spieltag"], "kmd": r["kbl_spieltag"], "draw": r["auslosung"]}
            for r in plan.get("runden", [])]


def pokal_anmeldung(system, config, saison, cups, managers, league_cfg):
    """Fuer die laufende Saison, solange es noch keinen Pokal gibt: Anmeldeschluss, Formular und die
    Anmeldungen (die Seite liest die Antworten zusaetzlich live aus der Google-Tabelle)."""
    an = _pokal_datei(system, "Anmeldung", saison)
    if not an or saison in cups:
        return None
    from scripts.pokal_auto import liga_kurz
    faktor = {n: utils.pokal_faktor(config, n, saison) for n in league_cfg}
    mitglieder, liga_bekannt = {}, False
    # Vorsaison: Wer dort in einer Liga war (z. B. Aufsteiger aus Liga 6, die beim Anlegen der neuen Saison
    # noch keinen Eintrag bekommen haben), ist bis zum 1. Spieltag "Liga wird geprueft" statt "ID nicht gefunden".
    namen = [x["name"] for x in config["seasons"]]
    vorsaison = namen[namen.index(saison) + 1] if saison in namen and namen.index(saison) + 1 < len(namen) else None
    for mid, m in managers.items():
        d = m.get(saison) if isinstance(m.get(saison), dict) else {}
        liga = d.get("League")
        if liga:
            liga_bekannt = True
            mitglieder[mid] = [m.get("Username") or "", liga_kurz(system, liga), 1 if faktor.get(liga) else 0]
        elif (m.get("Info") or {}).get("League") or (vorsaison and isinstance(m.get(vorsaison), dict)
                                                     and m[vorsaison].get("League")):
            mitglieder[mid] = [m.get("Username") or "", "", None]
    angemeldet = None
    if an.get("csv"):
        try:
            from scripts import pokal_auto
            antworten = pokal_auto.antworten_lesen(pokal_auto.antworten_laden(an["csv"]))
            ab, bis = pokal_auto.iso_lesen(an.get("ab")), pokal_auto.iso_lesen(an["schluss"])
            angemeldet = [[pokal_auto.iso(z), i, n] for z, i, n in antworten
                          if z and (not ab or z > ab) and z < bis]
        except Exception as e:
            print(f"   ⚠️  Pokal-Anmeldungen nicht lesbar: {e}")
    plaene = {k: [{"size": r["groesse"], "md": r["spieltag"], "kmd": r["kbl_spieltag"], "draw": r["auslosung"]}
                  for r in v] for k, v in (an.get("plaene") or {}).items()}
    return {"season": saison, "from": an.get("ab"), "until": an["schluss"], "until_md": an.get("schluss_spieltag", 2), "draw": an["auslosung"],
            "form": an.get("formular"), "csv": an.get("csv"), "members": mitglieder,
            "leagues_known": liga_bekannt, "entries": angemeldet, "plans": plaene}


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def build_system(system):
    config = utils.read_json(f"config/{system}")
    database = utils.read_json(f"league_systems/{system}/databases/{system}_database")
    cups = load_cups(system)
    live = load_live_draw(system)
    # Live-Auslosung: die frisch geloste Runde bleibt in der Pokal-Ansicht verborgen, bis die
    # Webseite sie gezogen hat (die Seite blendet sie danach aus auslosung.json ein).
    hidden_round = None
    if live and live.get("status") == "gezogen":
        r = cups.get(live.get("saison"), {}).get(str(live.get("runde")))
        if r is not None and not r.get("Results"):
            hidden_round = (live["saison"], str(live["runde"]))
    admin = str(config["admin_id"])
    prefix = config["league_system_shortcut"]

    seasons_cfg = sorted(config["seasons"], key=lambda s: s["name"])   # alt -> neu
    season_names = [s["name"] for s in seasons_cfg]
    current = season_names[-1]
    # Erinnerungs-Saisons (z. B. Quali 2019B): auf der Seite sichtbar, aber ohne Titel und KBL-Score
    quali = set(s["name"] for s in seasons_cfg if s.get("quali"))
    score_seasons = [s for s in season_names if s not in quali]

    league_level = {}
    league_cfg = {}
    for lc in config["leagues"]:
        for n in lc["names"]:
            league_level[n] = int(lc["level"])
            league_cfg[n] = lc

    managers = {mid: m for mid, m in database.items() if str(mid) != admin}
    # Platz und Punkte aus unseren Spieltagen (nur im Speicher, nur mit "punkte_aus_spieltagen")
    for (mid, s), (platz, punkte) in utils.abschluss_werte(database, config).items():
        managers[mid][s]["Place"], managers[mid][s]["Points"] = platz, punkte

    # Ligen frueherer Saisons mit fester Ebene (config "alte_ligen"), ohne Farbzonen
    for n, lv in (config.get("alte_ligen") or {}).items():
        league_level[n] = int(lv)
        base = next((lc for lc in config["leagues"] if int(lc["level"]) == int(lv)), {})
        league_cfg[n] = {"distribution": [], "kbl_score": base.get("kbl_score", []), "cup_factor": base.get("cup_factor")}

    # Ligen, die es frueher gab, aber nicht mehr in der Config stehen (z.B. "KWBL - Liga 4D"):
    # Level aus dem Namen ableiten und Zonen der gleichen Ebene verwenden.
    import re
    level_cfg = {int(lc["level"]): lc for lc in config["leagues"]}
    for m in database.values():
        for k, d in m.items():
            if k.startswith("20") and isinstance(d, dict) and d.get("League") and d["League"] not in league_level:
                hit = re.search(r"Liga\s*(\d+)", d["League"]) or re.search(r"\b[A-Z]+\s*(\d+)\s*-", d["League"])
                if hit:
                    lv = int(hit.group(1))
                    league_level[d["League"]] = lv
                    if k in quali:
                        league_cfg[d["League"]] = {"distribution": [], "kbl_score": []}   # keine Farbzonen
                    else:
                        league_cfg[d["League"]] = level_cfg.get(lv, {"distribution": [], "kbl_score": []})

    gap_est = {}
    gaps = read_gaps(system, gap_est)   # {Saison: [Ebenen ohne Tabellen]}, gap_est: Schaetzung je Saison

    def season_entry(m, s):
        d = m.get(s)
        if isinstance(d, dict) and d.get("League") and d["League"] in league_level:
            return d
        return None

    # ---------------- Saisons ----------------
    out_dir = os.path.join(OUT_DIR, "data", system)
    os.makedirs(out_dir, exist_ok=True)
    seasons_meta = []
    for scfg in seasons_cfg:
        s = scfg["name"]
        leagues = {}
        last_md = 0
        for mid, m in managers.items():
            d = season_entry(m, s)
            if not d:
                continue
            md = [p or 0 for p in (d.get("MdPoints") or [])]
            filled = [i for i, p in enumerate(md) if p]
            if filled:
                last_md = max(last_md, filled[-1])
            corr = utils.get_corrections(d)
            row = {"id": mid, "place": d.get("Place"), "points": d.get("Points"), "md": md}
            if corr:
                row["corr"] = {str(k): v for k, v in corr.items()}
            leagues.setdefault(d["League"], []).append(row)

        if not leagues:
            continue
        # Vorlaeufiger Stand des laufenden Spieltags (scripts/vorlaeufig.py): nur in die Tabellen
        # der Webseite, nicht in Score, Statistik oder Hall of Fame
        final_last_md = last_md
        provisional = None
        if s == current:
            from scripts import vorlaeufig
            v = vorlaeufig.lesen(system)
            if v and v.get("saison") == s and int(v.get("spieltag") or 0) > last_md:
                k = int(v["spieltag"])
                for rows in leagues.values():
                    for row in rows:
                        p = v["punkte"].get(str(row["id"]))
                        if p is None:
                            continue
                        if len(row["md"]) <= k:
                            row["md"] = row["md"] + [0] * (k + 1 - len(row["md"]))
                        row["md"][k] = p
                if any(v["punkte"].values()):
                    last_md = k
                    provisional = {"md": k, "at": v.get("abgerufen")}
        # Ligen nach Level, dann Name
        league_list = []
        for name in sorted(leagues, key=lambda n: (league_level[n], n)):
            lc = league_cfg[name]
            league_list.append({
                "name": name,
                "short": short_league(name),
                "level": league_level[name],
                "zones": lc.get("distribution", []),
                "rows": leagues[name],
            })
        ohne = sorted(t - int(scfg["first_matchday"]) + 1 for t in utils.nicht_gewertet(config, s))
        data = {
            "season": s,
            "current": s == current,
            "quali": s in quali,
            "first_matchday": int(scfg["first_matchday"]),
            "matchdays": int(scfg["matchday_number"]),
            "last_md": last_md,
            **({"unscored": ohne} if ohne else {}),
            **({"verteilt_ab": int(scfg["statistik_bis_spieltag"]) + 1} if scfg.get("statistik_bis_spieltag") else {}),
            "leagues": league_list,
            **({"provisional": provisional} if provisional else {}),
        }
        with open(os.path.join(out_dir, f"season_{s}.json"), "w", encoding="utf8") as fp:
            json.dump(data, fp, ensure_ascii=False, separators=(",", ":"))
        seasons_meta.append({
            "name": s,
            "current": s == current,
            "quali": s in quali,
            "last_md": final_last_md,
            **({"provisional": provisional} if provisional else {}),
            "matchdays": int(scfg["matchday_number"]),
            "first_matchday": int(scfg["first_matchday"]),
            "managers": sum(len(v) for v in leagues.values()),
            # Mindestzahl laut Platzierungen (falls in alten Saisons Manager in der DB fehlen)
            "min_managers": sum(max(len(v), max([r["place"] or 0 for r in v] or [0])) for v in leagues.values()),
            "levels": len(set(league_level[n] for n in leagues)),
            "leagues": [l["short"] for l in league_list],
            "has_cup": s in cups,
            **({"gaps": gaps[s]} if s in gaps else {}),
            **({"est_managers": gap_est[s]["managers"], "est_leagues": gap_est[s]["leagues"]} if s in gap_est else {}),
        })

    # ---------------- Pokal ----------------
    def cup_factor_of(mid, s):
        d = season_entry(managers.get(mid, {}), s)
        return utils.pokal_faktor(config, d["League"], s) if d else None

    def add_raw_points(matches, s):
        """Originale Spieltagspunkte (vor Liga-Faktor) ergaenzen. Der Spieltag einer Pokalrunde ist
        nicht gespeichert; er wird gesucht: der Spieltag, an dem Punkte x Faktor die Pokalpunkte ergeben."""
        rows = []
        for m in matches:
            for side, pkey in (("a", "pa"), ("b", "pb")):
                mid, p = m[side], m[pkey]
                f = cup_factor_of(mid, s) if mid != "Freilos" else None
                d = season_entry(managers.get(mid, {}), s) if mid != "Freilos" else None
                md = (managers.get(mid, {}).get(s) or {}).get("MdPoints") if d else None
                if p is not None and f is not None and md:
                    rows.append((m, side, p, f, md))
        if not rows:
            return
        best_k, best_hits = None, 0
        for k in range(1, max(len(r[4]) for r in rows)):
            hits = sum(1 for _, _, p, f, md in rows if k < len(md) and md[k] is not None and round(md[k] * f) == p)
            if hits > best_hits:
                best_k, best_hits = k, hits
        if best_k is None or best_hits < 0.7 * len(rows):
            return
        for m, side, p, f, md in rows:
            raw = md[best_k] if best_k < len(md) else None
            if raw is not None and round(raw * f) == p:
                m["r" + side] = raw

    cup_meta = []
    for s, cup in sorted(cups.items()):
        rounds = []
        for rnd in sorted(cup, key=int, reverse=True):
            if (s, rnd) == hidden_round:
                continue
            r = cup[rnd]
            results = normalize_results(r.get("Results"))
            res_map = {}
            for (a, pa), (b, pb) in results:
                res_map[(str(a), str(b))] = (pa, pb)
            matches = []
            for a, b in r.get("Matchups", []):
                a, b = str(a), str(b)
                pa, pb = res_map.get((a, b), (None, None))
                w = None
                winners = [str(x) for x in r.get("Winners", [])]
                if a in winners:
                    w = a
                elif b in winners:
                    w = b
                matches.append({"a": a, "b": b, "pa": pa, "pb": pb, "w": w})
            add_raw_points(matches, s)
            rounds.append({"size": int(rnd), "matches": matches, "done": bool(r.get("Winners"))})
        if not rounds:
            continue
        final = cup.get("2", {})
        winner = (final.get("Winners") or [None])[0]
        runner_up = None
        score = None
        if winner and final.get("Matchups"):
            a, b = [str(x) for x in final["Matchups"][0]]
            runner_up = b if a == str(winner) else a
            fr = normalize_results(final.get("Results"))
            if fr:
                (ia, pa), (ib, pb) = fr[0]
                score = [pa, pb] if str(ia) == str(winner) else [pb, pa]
        # Liga der Teilnehmer in dieser Saison
        part_league = {}
        for rd in rounds:
            for mt in rd["matches"]:
                for x in (mt["a"], mt["b"]):
                    if x != "Freilos" and x not in part_league:
                        d = season_entry(managers.get(x, {}), s)
                        part_league[x] = short_league(d["League"]) if d else None
        cup_plan = pokal_plan(system, s)
        with open(os.path.join(out_dir, f"cup_{s}.json"), "w", encoding="utf8") as fp:
            json.dump({"season": s, "rounds": rounds, "leagues": part_league, "plan": cup_plan}, fp,
                      ensure_ascii=False, separators=(",", ":"))
        cup_meta.append({
            "season": s,
            "winner": str(winner) if winner else None,
            "runner_up": runner_up,
            "score": score,
            "participants": len(part_league),
            "current_round": rounds[-1]["size"] if rounds else None,
            "finished": bool(winner),
        })

    # ---------------- Manager, Titel, KBL-Score ----------------
    finished_seasons = [s["name"] for s in seasons_meta if not s["current"]]
    level1 = [n for n, lv in league_level.items() if lv == 1]
    mgr_out = {}
    champions = []
    score_rows = []
    score_mismatch = 0
    for mid, m in managers.items():
        career = []
        titles = {"gold": [], "silver": [], "bronze": [], "cup": [], "cup_final": []}
        score_total = 0
        per_season = {}
        for s in season_names:
            d = season_entry(m, s)
            cup = cups.get(s)
            cr = cup_round_reached(cup, mid) if cup else 32
            if d:
                ls = 0 if s in quali else league_score(d.get("Place"), d["League"], config)
                cs = 0 if s in quali else cup_score(cr, config)
                score_total += ls + cs
                if s not in quali:
                    per_season[s] = [ls, cs]
                career.append({
                    "s": s,
                    "league": short_league(d["League"]),
                    "level": league_level[d["League"]],
                    "place": d.get("Place"),
                    "points": d.get("Points"),
                    "cup": cr if cup and mid in cups_participants(cup) else None,
                    "score": ls + cs,
                    **({"q": 1} if s in quali else {}),
                })
                if s in finished_seasons and s not in quali and d["League"] in level1 and d.get("Place") in (1, 2, 3):
                    key = {1: "gold", 2: "silver", 3: "bronze"}[d["Place"]]
                    titles[key].append(s)
            if cup and cr == 0:
                titles["cup"].append(s)
            elif cup and cr == 2:
                titles["cup_final"].append(s)
        # Saisons, in denen der Manager vermutlich in einer Liga ohne Tabelle spielte:
        # kein Eintrag, aber direkt davor und danach in der Ebene darueber oder in dieser Ebene
        mgaps = []
        for s, lvls in gaps.items():
            if s not in season_names or season_entry(m, s):
                continue
            i = season_names.index(s)
            if i == 0 or i + 1 >= len(season_names):
                continue
            a, b = season_entry(m, season_names[i - 1]), season_entry(m, season_names[i + 1])
            for lv in lvls:
                if a and b and league_level[a["League"]] >= lv - 1 and league_level[b["League"]] >= lv - 1:
                    mgaps.append({"s": s, "level": lv})
                    break
        stored = (m.get("Info") or {}).get("KBL Score")
        if stored is not None and stored != score_total:
            score_mismatch += 1
        info = m.get("Info") or {}
        mgr_out[mid] = {
            "n": (m.get("Username") or "?").strip(),
            "league": short_league(info.get("League")),
            "score": score_total,
            "career": career,
            "titles": {k: v for k, v in titles.items() if v},
            **({"gaps": mgaps} if mgaps else {}),
        }
        if score_total:
            score_rows.append({"id": mid, "total": score_total, "seasons": per_season})

    # Meistertafel
    for s in finished_seasons:
        if s in quali:
            continue
        podium = {}
        for mid, m in managers.items():
            d = season_entry(m, s)
            if d and d["League"] in level1 and d.get("Place") in (1, 2, 3):
                podium[d["Place"]] = {"id": mid, "points": d.get("Points")}
        if podium:
            champions.append({"season": s, "podium": [podium.get(i) for i in (1, 2, 3)]})

    score_rows.sort(key=lambda r: r["total"], reverse=True)

    # ---------------- Spieltag-Extras (Kaderwerte, Aufstellungen, Elfen) ----------------
    extras_seasons = export_extras(system, out_dir)
    from scripts import statistik
    statistik.build(system, seasons_cfg, quali, managers, league_level, short_league, out_dir)

    index = {
        "system": system,
        "name": config["league_system_name"],
        "short": prefix,
        "generated": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "current": current,
        "seasons": list(reversed(seasons_meta)),
        "cup_scores": config["cup_scores"],
        "managers": mgr_out,
        "champions": list(reversed(champions)),
        "cups": list(reversed(cup_meta)),
        "kbl_score": {"seasons": score_seasons, "rows": score_rows},
        "extras": extras_seasons,
        "structure": [{
            "level": int(lc["level"]),
            "leagues": [short_league(n) for n in lc["names"]],
            "score_first": (lc.get("kbl_score") or [0])[0],
            "cup_factor": utils.pokal_faktor(config, saison=current, ebene=int(lc["level"])),
            "zones": lc.get("distribution", []),
        } for lc in sorted(config["leagues"], key=lambda l: int(l["level"]))],
        "info": info_html(system),
        "wettbewerb": config.get("wettbewerb_name") or "Bundesliga",   # fuer "...-Spieltag 5"
        "marktwerte": config.get("marktwerte") or "bundesliga",        # Liga der Marktwert-Uebersicht
        "gaps": [{"s": s, "levels": lv} for s, lv in sorted(gaps.items())],
        "pokal_anmeldung": pokal_anmeldung(system, config, current, cups, managers, league_cfg),
        # Pokal-Faktoren je Saison (fuer die Leiste "Liga-Faktor" in der Pokal-Ansicht)
        "cup_factors": {s: {str(int(lc["level"])): utils.pokal_faktor(config, saison=s, ebene=int(lc["level"]))
                            for lc in config["leagues"]} for s in sorted(set(cups) | {current})},
        "transfers": export_transfers(system, config, out_dir),
    }
    with open(os.path.join(out_dir, "index.json"), "w", encoding="utf8") as fp:
        json.dump(index, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"✅ {prefix}: {len(seasons_meta)} Saisons, {len(cup_meta)} Pokale, {len(mgr_out)} Manager exportiert."
          + (f" ({score_mismatch} KBL-Scores weichen vom gespeicherten Wert ab - kbl_score neu laufen lassen)" if score_mismatch else ""))
    # Logo fuer die Kopfleiste (quadratisches Zeichen), falls vorhanden
    icon_src = f"league_systems/{system}/logo_icon.png"
    has_icon = os.path.exists(icon_src)
    if has_icon:
        shutil.copy(icon_src, os.path.join(out_dir, "logo_icon.png"))
    entry = {"id": system, "short": prefix, "name": config["league_system_name"], "icon": has_icon}
    draw_path = os.path.join(out_dir, "auslosung.json")
    if live:
        draw = {"season": live["saison"], "round": live["runde"], "start": live["start"],
                "sec": live.get("sekunden", 5), "n": live.get("teilnehmer"), "byes": live.get("freilose", 0),
                "first": bool(live.get("erste_runde")), "status": live["status"], "pairs": None}
        if live["status"] == "gezogen":
            r = cups.get(live["saison"], {}).get(str(live["runde"]), {})
            people = {}
            # Ersatz aus der Teilnehmerliste (neue Manager stehen evtl. noch nicht in der Datenbank)
            csv_people = {}
            csv_path = f"league_systems/{system}/cup/{prefix}Cup_Participants_{live['saison']}.csv"
            if os.path.exists(csv_path):
                import csv
                with open(csv_path, newline="", encoding="utf8") as fp:
                    for row in list(csv.reader(fp))[1:]:
                        if len(row) >= 4:
                            lg = row[3].strip()
                            if lg.upper().startswith(prefix + " "):
                                lg = "Liga " + lg[len(prefix) + 1:]
                            csv_people[row[1].strip()] = {"n": row[2].strip(), "l": lg}
            for pair in r.get("Matchups", []):
                for x in pair:
                    x = str(x)
                    if x == "Freilos" or x in people:
                        continue
                    m = managers.get(x, {})
                    d = season_entry(m, live["saison"])
                    alt = csv_people.get(x, {})
                    people[x] = {"n": m.get("Username") or alt.get("n") or ("ID " + x),
                                 "l": short_league(d["League"]) if d else alt.get("l", "")}
            draw["pairs"] = [[str(a), str(b)] for a, b in r.get("Matchups", [])]
            draw["people"] = people
        with open(draw_path, "w", encoding="utf8") as fp:
            json.dump(draw, fp, ensure_ascii=False, separators=(",", ":"))
        entry["draw"] = {k: draw[k] for k in ("season", "round", "start", "sec", "n", "byes", "first", "status")}
    elif os.path.exists(draw_path):
        os.remove(draw_path)
    return entry


def read_gaps(system, estimates=None):
    """config/<system>_luecken.txt: Ligen, fuer die es keine Tabellen mehr gibt.
    Je Zeile  Saison; Ebene[; Anzahl Ligen; Manager je Liga]   z. B.  2021A; 5; 6; 17
    (// = Kommentar). Die optionale Schaetzung fliesst nur in die Saison-Historie ein.
    estimates: dict, wird mit {Saison: {"managers": n, "leagues": n}} gefuellt."""
    path = f"config/{system}_luecken.txt"
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8-sig") as fp:
        for raw in fp:
            line = raw.split("//")[0].strip()
            if not line:
                continue
            parts = [x.strip() for x in line.replace(",", ";").split(";")]
            try:
                out.setdefault(parts[0], []).append(int(parts[1]))
                if estimates is not None and len(parts) >= 4 and parts[2] and parts[3]:
                    e = estimates.setdefault(parts[0], {"managers": 0, "leagues": 0})
                    e["leagues"] += int(parts[2])
                    e["managers"] += int(parts[2]) * int(parts[3])
            except (IndexError, ValueError):
                print(f"   Hinweis: Zeile in {path} nicht verstanden: {raw.strip()}")
    return out


def _inline(text):
    """Text sicher machen, dann **fett** und [Linktext](https://...) erlauben."""
    import html
    import re
    t = html.escape(text, quote=True)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)",
               r'<a href="\2" target="_blank" rel="noopener">\1</a>', t)
    return t


def info_html(system):
    """Liest config/<system>_info.txt (frei bearbeitbar) und macht daraus HTML.
    Format:  # Ueberschrift   |  ## Zwischenueberschrift  |  - Aufzaehlungspunkt  |  leere Zeile = neuer Absatz
             **fett**  |  [Linktext](https://...)
    Fehlt die Datei, bleibt der Bereich auf der Webseite einfach weg."""
    path = f"config/{system}_info.txt"
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig") as fp:
        lines = fp.read().splitlines()
    sections, cur, para, items = [], None, [], []

    def flush():
        if cur is None:
            return
        if para:
            cur["html"] += "<p>" + " ".join(_inline(x) for x in para) + "</p>"
            para.clear()
        if items:
            cur["html"] += "<ul>" + "".join("<li>" + _inline(x) + "</li>" for x in items) + "</ul>"
            items.clear()

    for raw in lines:
        line = raw.strip()
        if line.startswith("//"):
            continue  # Kommentarzeile, erscheint nicht auf der Seite
        if line.startswith("# "):
            flush()
            cur = {"title": line[2:].strip(), "html": ""}
            sections.append(cur)
        elif cur is None:
            continue
        elif line.startswith("## "):
            flush()
            cur["html"] += "<h3>" + _inline(line[3:].strip()) + "</h3>"
        elif line == "{{auf-abstieg}}":
            # Platzhalter: hier zeichnet die Webseite das Auf-/Abstiegs-Schaubild aus der Config
            flush()
            cur["html"] += '<div data-slot="aufabstieg"></div>'
        elif line.startswith("- "):
            if para:
                flush()
            items.append(line[2:].strip())
        elif not line:
            flush()
        else:
            if items:
                flush()
            para.append(line)
    flush()
    return [s for s in sections if s["html"]]


def export_extras(system, out_dir):
    """Kopiert league_systems/<system>/extras/<Saison>.json fuer die Webseite (mit Spielernamen).
    Gibt die Saisons mit Daten zurueck (neueste zuerst)."""
    folder = f"league_systems/{system}/extras"
    if not os.path.isdir(folder):
        return []
    players_path = os.path.join(folder, "spieler.json")
    players = {}
    if os.path.exists(players_path):
        with open(players_path, encoding="utf8") as fp:
            players = json.load(fp)
    seasons = []
    for fn in sorted(os.listdir(folder)):
        if not fn.endswith(".json") or fn == "spieler.json":
            continue
        with open(os.path.join(folder, fn), encoding="utf8") as fp:
            data = json.load(fp)
        if not data.get("md"):
            continue
        used = set()
        mds = {}
        for md, d in data["md"].items():
            for m in d["managers"].values():
                used.update(m["lp"])
            mds[md] = {
                "bl": d.get("bl"),
                "m": {uid: [short_league(m["l"]), m["mdp"], m["tv"], m["lp"]] for uid, m in d["managers"].items()},
                "pts": d.get("points", {}),
                "elfs": d.get("elfs", {}),
            }
        pl = {}
        for pid in used:
            p = players.get(pid, {})
            pl[pid] = [p.get("n") or pid, p.get("pos") or 0, p.get("tn") or ""]
        season = data.get("season") or fn[:-5]
        with open(os.path.join(out_dir, f"extras_{season}.json"), "w", encoding="utf8") as fp:
            json.dump({"season": season, "md": mds, "players": pl}, fp, ensure_ascii=False, separators=(",", ":"))
        seasons.append(season)
    return sorted(seasons, reverse=True)


_participants_cache = {}


# ---------------------------------------------------------------------------
# Spieler-Marktwerte (Reiter "Spieler-Marktwerte", unabhaengig vom Ligasystem)
# ---------------------------------------------------------------------------
MW_ORDNER = "marktwerte"
MW_LIGEN = [("bundesliga", "Bundesliga"), ("2-bundesliga", "2. Bundesliga"),
            ("la-liga", "La Liga"), ("frauen-bundesliga", "Frauen-Bundesliga")]
MW_TAGE = [1, 3, 7, 14]
MW_POS = {"1": "Tor", "2": "Abwehr", "3": "Mittelfeld", "4": "Sturm"}


def export_transfers(system, config, out_dir):
    """Transfers der aktuellen Saison (scripts/transfers_sammeln.py) als data/<system>/transfers.json.
    Zeile: [Zeit, Liga kurz, Spieler-ID, Spieler, Verein, Preis, von, an] (von/an leer = Kickbase-Markt)."""
    if not (config.get("transfers") or {}).get("automatik"):
        return None
    saison = config["seasons"][0]["name"]
    pfad = os.path.join("league_systems", system, "transfers", saison + ".json")
    if not os.path.exists(pfad):
        return None
    with open(pfad, encoding="utf8") as fp:
        d = json.load(fp)
    # Verein je Spieler aus dem neuesten Marktwert-Stand der Liga
    verein = {}
    ordner = os.path.join(MW_ORDNER, config.get("marktwerte") or "bundesliga")
    tage = sorted(f for f in os.listdir(ordner) if f.endswith(".csv")) if os.path.isdir(ordner) else []
    if tage:
        verein = {pid: (z.get("Verein") or "") for pid, z in _mw_zeilen(os.path.join(ordner, tage[-1])).items()}
    zeilen = sorted(d.get("transfers", {}).values(), key=lambda t: t["dt"], reverse=True)
    out = [[t["dt"], short_league(t["l"]), t["pi"], t["pn"], verein.get(t["pi"], ""), t.get("trp") or 0,
            t.get("von") or "", t.get("an") or ""] for t in zeilen]
    ligen = [{"l": short_league(i["name"]), "reset": i.get("reset")} for i in d.get("ligen", {}).values()]
    with open(os.path.join(out_dir, "transfers.json"), "w", encoding="utf8") as fp:
        json.dump({"saison": saison, "stand": d.get("stand"), "ligen": ligen, "t": out}, fp,
                  ensure_ascii=False, separators=(",", ":"))
    return {"saison": saison, "stand": d.get("stand"), "anzahl": len(out),
            "gestartet": sum(1 for l in ligen if l["reset"]), "ligen": len(ligen)}


def _mw_zeilen(pfad):
    import csv
    with open(pfad, encoding="utf8") as fp:
        return {z["Spieler-ID"]: z for z in csv.DictReader(fp, delimiter=";")}


def _mw_lesen(pfad):
    import csv
    with open(pfad, encoding="utf-8") as fp:
        return {z["Spieler-ID"]: z for z in csv.DictReader(fp, delimiter=";")}


def export_marktwerte(out_dir):
    """Je Liga: neuester Tagesstand + Differenz zu 1/3/7/14 Tagen vorher (nur exakte Tagesdateien)
    als JSON fuer die Seite und als CSV zum Herunterladen."""
    import csv
    from datetime import date, timedelta
    ziel = os.path.join(out_dir, "data", "marktwerte")
    index = []
    for ordner, name in MW_LIGEN:
        quelle = os.path.join(MW_ORDNER, ordner)
        tage = sorted(f[:-4] for f in os.listdir(quelle) if f.endswith(".csv")) if os.path.isdir(quelle) else []
        if not tage:
            continue
        stand = tage[-1]
        heute = _mw_lesen(os.path.join(quelle, stand + ".csv"))
        vergleich = {}
        for t in MW_TAGE:
            d = (date.fromisoformat(stand) - timedelta(days=t)).isoformat()
            vergleich[t] = (d, _mw_lesen(os.path.join(quelle, d + ".csv"))) if d in tage else (None, {})
        # Saisonstatistik (von scripts/marktwerte_sammeln.py, je Spieler einmal pro Spieltag geholt)
        stat, stat_md = {}, None
        stat_pfad = os.path.join(quelle, "statistik.json")
        if os.path.exists(stat_pfad):
            with open(stat_pfad, encoding="utf8") as fp:
                sd = json.load(fp)
            stat, stat_md = sd.get("spieler", {}), sd.get("spieltag")
        spieler = []
        for pid, z in heute.items():
            mw = int(z["Marktwert"])
            diffs = [mw - int(vergleich[t][1][pid]["Marktwert"]) if pid in vergleich[t][1] else None for t in MW_TAGE]
            st = stat.get(pid) or {}
            # Spalten 10-13: Gesamtpunkte, Durchschnitt, Einsaetze, Startelf (None = noch nicht geholt)
            # Spalte 14: Vorname (aus dem Spieler-Detail, "" = keiner/noch nicht geholt)
            spieler.append([pid, z["Spieler"], z["Verein"], z["Vereinsname"], MW_POS.get(z["Position"], ""), mw] + diffs
                           + [st.get("tp"), st.get("ap"), st.get("e"), st.get("s"), st.get("fn") or ""])
        spieler.sort(key=lambda r: -r[5])
        # Verlauf des Gesamtmarktwerts aller Spieler der Liga: [Datum, Summe, Anzahl Spieler] je Tagesdatei
        verlauf, verlauf_vereine = [], {}
        for t in tage:
            tag = heute if t == stand else _mw_lesen(os.path.join(quelle, t + ".csv"))
            if tag:
                verlauf.append([t, sum(int(z["Marktwert"]) for z in tag.values()), len(tag)])
                je = {}
                for z in tag.values():
                    v = je.setdefault(z["Verein"], [0, 0])
                    v[0] += int(z["Marktwert"])
                    v[1] += 1
                for k, (s, n) in je.items():
                    verlauf_vereine.setdefault(k, []).append([t, s, n])
        name_zu_kuerzel = {z["Vereinsname"]: z["Verein"] for z in heute.values() if z.get("Vereinsname")}
        # Aeltere Tage aus den frueheren Discord-Listen (nur Summen), vor der ersten eigenen Tagesdatei
        alt_bis = None
        alt_pfad = os.path.join(quelle, "verlauf_alt.json")
        if os.path.exists(alt_pfad):
            with open(alt_pfad, encoding="utf8") as fp:
                alt_daten = json.load(fp)
            alt = [r for r in alt_daten.get("tage", []) if not verlauf or r[0] < verlauf[0][0]]
            if alt:
                alt_bis = alt[-1][0]
                verlauf = alt + verlauf
                # je Verein: die alten Listen fuehren den Vereinsnamen ("Mannschaft") -> Kuerzel wie heute
                vor = {}
                for t in [r[0] for r in alt]:
                    for vname, (s, n) in (alt_daten.get("vereine") or {}).get(t, {}).items():
                        k = name_zu_kuerzel.get(vname)
                        if k:
                            vor.setdefault(k, []).append([t, s, n])
                for k, reihe in vor.items():
                    verlauf_vereine[k] = reihe + verlauf_vereine.get(k, [])
        os.makedirs(ziel, exist_ok=True)
        with open(os.path.join(ziel, ordner + ".json"), "w", encoding="utf8") as fp:
            json.dump({"liga": name, "stand": stand, "seit": tage[0],
                       "vergleich": {str(t): vergleich[t][0] for t in MW_TAGE}, "spieler": spieler, "verlauf": verlauf, "verlauf_alt_bis": alt_bis,
                       "verlauf_vereine": verlauf_vereine,
                       "statistik": stat_md},
                      fp, ensure_ascii=False, separators=(",", ":"))
        # utf-8-sig + Semikolon: oeffnet sich in Excel direkt richtig
        with open(os.path.join(ziel, ordner + ".csv"), "w", encoding="utf-8-sig", newline="") as fp:
            w = csv.writer(fp, delimiter=";")
            w.writerow(["Vorname", "Nachname", "Verein", "Position", "Marktwert %s" % stand]
                       + ["Differenz %d Tag%s" % (t, "" if t == 1 else "e") for t in MW_TAGE]
                       + ["Punkte", "Punkte-Schnitt", "Einsaetze", "Startelf"])
            for r in spieler:
                w.writerow([r[14], r[1], r[3] or r[2], r[4], r[5]] + ["" if v is None else v for v in r[6:14]])
        index.append({"id": ordner, "name": name, "stand": stand, "spieler": len(spieler)})
    if index:
        with open(os.path.join(ziel, "index.json"), "w", encoding="utf8") as fp:
            json.dump(index, fp, ensure_ascii=False)
    return index


def cups_participants(cup):
    key = id(cup)
    if key not in _participants_cache:
        ids = set()
        for r in cup.values():
            for a, b in r.get("Matchups", []):
                ids.update([str(a), str(b)])
        ids.discard("Freilos")
        _participants_cache[key] = ids
    return _participants_cache[key]


def main(systems):
    os.makedirs(OUT_DIR, exist_ok=True)
    built = []
    for system in systems:
        if os.path.exists(f"league_systems/{system}/databases/{system}_database.json"):
            built.append(build_system(system))
    # bereits vorhandene Systeme behalten, wenn nur eines gebaut wurde
    systems_file = os.path.join(OUT_DIR, "data", "systems.json")
    existing = []
    if os.path.exists(systems_file):
        with open(systems_file, encoding="utf8") as fp:
            existing = json.load(fp)
    by_id = {s["id"]: s for s in existing}
    by_id.update({s["id"]: s for s in built})
    ordered = [by_id[s] for s in SYSTEMS if s in by_id]
    with open(systems_file, "w", encoding="utf8") as fp:
        json.dump(ordered, fp, ensure_ascii=False)
    mw = export_marktwerte(OUT_DIR)
    if mw:
        print("💶 Spieler-Marktwerte: " + ", ".join("%s %s" % (l["name"], l["stand"]) for l in mw))
    shutil.copy(TEMPLATE, os.path.join(OUT_DIR, "index.html"))
    # Trophaeen-Bilder (Meisterschale/Pokal ohne Gravur) mitkopieren
    tro_src = os.path.join(os.path.dirname(TEMPLATE), "trophaeen")
    if os.path.isdir(tro_src):
        tro_dst = os.path.join(OUT_DIR, "trophaeen")
        os.makedirs(tro_dst, exist_ok=True)
        for fn in os.listdir(tro_src):
            shutil.copy(os.path.join(tro_src, fn), os.path.join(tro_dst, fn))
    open(os.path.join(OUT_DIR, ".nojekyll"), "w").close()
    print(f"🌐 Webseite gebaut: {OUT_DIR}/index.html")


if __name__ == "__main__":
    args = [a.lower() for a in sys.argv[1:]]
    main(args or SYSTEMS)
