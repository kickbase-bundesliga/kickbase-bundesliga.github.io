"""
This script needs to be callled if the data of a new matchday should be added to the local database.
"""

import sys
sys.path.append("./")
from scripts import utils


def fill_database(system, matchday_real, season):
    matchday_kbl = utils.get_kbl_matchday(matchday_real, season["name"], system)
    user, leagues, adm_id, kickbase = utils.login_account(system)
    filename = f"league_systems/{system}/databases/{system}_database"
    utils.backup_file(filename)
    valid_league_names = utils.get_valid_league_names(system)
    database = utils.read_json(filename)
    ohne_wertung = matchday_real in utils.nicht_gewertet(utils.read_json("config/" + system), season["name"])
    if ohne_wertung:
        print(f"🚫 Spieltag {matchday_real} wird in Saison {season['name']} nicht gewertet - alle bekommen 0 Punkte.")

    # Ligen, in denen dieser Spieltag schon eingespielt ist (= erneuter Abruf, z. B. Nachkontrolle)
    schon_da = set()
    for d in database.values():
        sd = d.get(season["name"]) if isinstance(d, dict) else None
        if isinstance(sd, dict) and matchday_kbl and matchday_kbl < len(sd.get("MdPlace") or []) and sd["MdPlace"][matchday_kbl]:
            schon_da.add(sd.get("League"))

    # Loop over all leagues and managers
    gesehen = {}
    gewechselt = {}   # Manager-ID -> Liga dieser Saison (hat die Liga nach Saisonende schon gewechselt)
    for league in leagues:
        if league.name in valid_league_names:
            managers = kickbase.league_users(league)
            for manager in managers:
                manager_id = manager.i
                alte_liga = liga_gewechselt(database, manager_id, season["name"], league.name)
                if alte_liga:
                    # Umschichten der Ligen fuer die naechste Saison, waehrend die Nachkontrolle den
                    # letzten Spieltag noch einmal holt: die Saisondaten (Liga, Punkte, Platz) bleiben.
                    print(f"↪️  {manager.n} ({manager_id}) ist schon von {alte_liga} nach {league.name} "
                          f"gewechselt - Daten der Saison {season['name']} bleiben unveraendert.")
                    gewechselt[manager_id] = alte_liga
                    continue
                if manager_id != adm_id and manager_id in gesehen:
                    # z. B. Umzug zum Saisonstart noch nicht fertig: es zaehlt die zuletzt gelesene Liga
                    print(f"⚠️  {manager.n} ({manager_id}) ist in mehreren Ligen: {gesehen[manager_id]} und {league.name}.")
                gesehen[manager_id] = league.name

                sd_alt = (database.get(manager_id) or {}).get(season["name"]) or {}
                if manager_id != adm_id and league.name in schon_da and not sd_alt.get("League"):
                    # Erneuter Abruf: neu in der Liga -> gehoert zur naechsten Saison bzw. kommt mit dem
                    # naechsten Spieltag dazu, nicht nachtraeglich in einen schon abgerechneten.
                    print(f"↪️  {manager.n} ({manager_id}) ist neu in {league.name} - beim erneuten Abruf uebersprungen.")
                    continue

                # If it's not the admin, extract data from API
                if manager_id != adm_id:
                    print(f"➕ Adding data for {manager.n} with the ID {manager_id}.")
                    managerProfile = kickbase.league_user_dashboard(league, manager_id)
                    managerSeasonStats = kickbase.league_user_performance(league, manager_id)

                    correction_total = None
                    try:
                        season_info = managerSeasonStats.it[-1]
                        if matchday_kbl != 0 and season_info['it'] == []:
                            season_info = managerSeasonStats.it[-2]
                        manager_total_points = season_info['tp']
                        mday_info = season_info['it'][matchday_kbl - 1]
                        manager_mdPoints = mday_info['mdp']
                        manager_mdPlace = managerProfile.pl
                        # Admin-Korrektur = Gesamtpunkte laut Kickbase minus Summe ALLER
                        # Spieltagspunkte aus derselben Antwort (nicht aus unserer DB,
                        # sonst wuerden beim Nachtragen alter Spieltage die Punkte
                        # spaeterer Spieltage faelschlich als Korrektur gelten).
                        correction_total = manager_total_points - sum(
                            (md.get('mdp') or 0) for md in season_info['it'])
                        print(f"   His matchday points are: {manager_mdPoints}.")
                    # It the extracting is not possible, assume 0 points.
                    except Exception:
                        manager_total_points = 0
                        manager_mdPoints = 0
                        manager_mdPlace = 17
                        print("   Exception, no data found, adding 0 points and last place")

                    if league.name in schon_da and zurueckgesetzt(
                            sd_alt, matchday_kbl, manager_total_points, manager_mdPoints):
                        print(f"   🛡️  {manager.n} ({manager_id}): Kickbase liefert keine Punkte mehr (Liga "
                              f"zurueckgesetzt?) - gespeicherte Daten bleiben unveraendert.")
                        continue

                    if ohne_wertung:
                        manager_mdPoints = 0

                    if manager_id not in database or season["name"] not in database[manager_id]:
                        # Nachruecker waehrend der Saison: Eintrag wie beim Saisonstart anlegen
                        from scripts import league_system_manager
                        league_system_manager.change_database(
                            [manager_id], database, utils.read_json("config/" + system))
                        if int(manager_id) in database:
                            database[manager_id] = database.pop(int(manager_id))
                        print(f"   ➕ Neu in der Datenbank: {manager.n} ({manager_id})")

                    update_database_in_memory(
                        database, matchday_kbl, season["name"], league.name,
                        manager_id, manager.n, managerProfile.pl,
                        manager_total_points, manager_mdPoints, manager_mdPlace
                    )

                    if correction_total is not None:
                        delta = utils.record_correction(
                            database[manager_id][season["name"]], matchday_kbl, correction_total)
                        if delta:
                            print(f"   ✏️  Admin-Korrektur erkannt: {delta:+d} Punkte (Spieltag {matchday_kbl}).")

    rank_managers_by_total_mdpoints(database, leagues, valid_league_names, season["name"], matchday_kbl, kickbase,
                                    gewechselt)
    utils.write_json(filename, database, True)


def liga_gewechselt(database, manager_id, season_name, liga):
    """Alte Liga, wenn der Manager in dieser (schon gespielten) Saison in einer anderen Liga stand und jetzt
    in `liga` ist - sonst None. Neue Saisons (noch ohne Liga und Punkte) sind nie betroffen."""
    d = (database.get(manager_id) or {}).get(season_name)
    if not isinstance(d, dict):
        return None
    alt = d.get("League")
    if alt and alt != liga and any(d.get("MdPoints") or []):
        return alt
    return None


def zurueckgesetzt(sd, matchday_kbl, neu_gesamt, neu_md):
    """Reset-Schutz beim erneuten Abruf: True, wenn die Liga offenbar schon zurueckgesetzt ist (Hard Reset
    vor der neuen Saison). Dann duerfen die gespeicherten Punkte nicht mit Nullen ueberschrieben werden."""
    punkte = sd.get("MdPoints") or []
    if not any(punkte):
        return False
    alt_md = punkte[matchday_kbl] if matchday_kbl < len(punkte) else 0
    if alt_md and not neu_md:
        return True
    if not neu_gesamt:
        return True
    summe = sum(p or 0 for p in punkte)
    return summe > 1000 and (neu_gesamt or 0) < summe / 2


def rank_managers_by_total_mdpoints(database, leagues, valid_league_names, season_name, matchday_kbl, kickbase,
                                    gewechselt=None):
    gewechselt = gewechselt or {}
    for league in leagues:
        if league.name not in valid_league_names:
            continue

        # Platzierung: wer jetzt in der Liga ist (ohne Zugaenge, die diese Saison in einer anderen Liga
        # gespielt haben) plus alle, die diese Saison in der Liga gespielt und sie inzwischen verlassen haben
        # (Umschichten nach dem letzten Spieltag, Aussteiger waehrend der Saison).
        mitglieder = [m.i for m in kickbase.league_users(league)
                      if m.i not in gewechselt and not liga_gewechselt(database, m.i, season_name, league.name)]
        # Ebenso Aussteiger: wer diese Saison in der Liga gespielt hat und vor dem Spieltag ausgetreten ist,
        # behaelt seine Punkte und wird mitplatziert (sonst bliebe sein alter Platz stehen).
        for mid, d in database.items():
            sd = d.get(season_name) if isinstance(d, dict) else None
            if mid in mitglieder or not isinstance(sd, dict) or sd.get("League") != league.name:
                continue
            mitglieder.append(mid)
        league_managers = []
        for manager_id in mitglieder:
            if manager_id in database and season_name in database[manager_id]:
                # Platzierung inkl. Admin-Korrekturen
                total = utils.total_points_upto(database[manager_id][season_name], matchday_kbl)
                league_managers.append((manager_id, total))

        # Sort managers descending by total points
        ranked = sorted(league_managers, key=lambda x: x[1], reverse=True)

        for rank, (manager_id, _) in enumerate(ranked, start=1):
            if season_name in database[manager_id]:
                sdata = database[manager_id][season_name]
                sdata.setdefault('MdPlace', [])
                sdata['MdPlace'][matchday_kbl] = rank
                # Die Platzierung aus dem Kickbase-Dashboard (pl) beruecksichtigt
                # Admin-Korrekturen nicht. Deshalb den Platz selbst setzen - aber nur,
                # wenn dies der neueste eingetragene Spieltag ist (Nachtragen alter
                # Spieltage soll den aktuellen Platz nicht ueberschreiben).
                filled = [i for i, p in enumerate(sdata.get('MdPoints', [])) if p]
                if not filled or matchday_kbl >= filled[-1]:
                    sdata['Place'] = rank
                    database[manager_id]['Info']['Place'] = rank


def pre_season(system, season):
    matchday_kbl = 0
    user, leagues, adm_id, kickbase = utils.login_account(system)
    filename = f"league_systems/{system}/databases/{system}_database"
    valid_league_names = utils.get_valid_league_names(system)
    database = utils.read_json(filename)

    for league in leagues:
        if league.name in valid_league_names:
            managers = kickbase.league_users(league)
            for manager in managers:
                manager_id = manager.i

                if manager_id != adm_id:
                    print(f"➕ Adding preseason data for {manager.n} with ID {manager_id}.")                   
                    manager_place = 0
                    manager_points = 0
                    manager_mdPoints = 0
                    manager_mdPlace = 0

                    if manager_id not in database or season["name"] not in database[manager_id]:
                        # Nachruecker waehrend der Saison: Eintrag wie beim Saisonstart anlegen
                        from scripts import league_system_manager
                        league_system_manager.change_database(
                            [manager_id], database, utils.read_json("config/" + system))
                        if int(manager_id) in database:
                            database[manager_id] = database.pop(int(manager_id))
                        print(f"   ➕ Neu in der Datenbank: {manager.n} ({manager_id})")

                    update_database_in_memory(
                        database, matchday_kbl, season["name"], league.name,
                        manager_id, manager.n, manager_place,
                        manager_points, manager_mdPoints, manager_mdPlace
                    )

    utils.write_json(filename, database, True)
                    

def update_database_in_memory(database, matchday_kbl, season, l_name, m_id, m_name, m_place, m_points, m_mdPoints, m_mdPlace):
    database[m_id]['Username'] = m_name
    database[m_id]['Info']['League'] = l_name
    database[m_id]['Info']['Place'] = m_place
    database[m_id][season]['League'] = l_name
    database[m_id][season]['Place'] = m_place
    database[m_id][season]['Points'] = m_points
    database[m_id][season]['MdPoints'][matchday_kbl] = m_mdPoints
    database[m_id][season]['MdPlace'][matchday_kbl] = m_mdPlace


def main():
    valid_systems = set(utils.alle_systeme())
    while True:
        system = input("❓ Which league system data do you want to update? (" + "/".join(utils.alle_systeme()) + "): ").strip().lower()       
        if system in valid_systems:
            print(f"✅ Selected {system.upper()}.")
            break
        else:
            print("❌ Invalid selection. Please enter one of: " + ", ".join(utils.alle_systeme()) + "")

    season = utils.get_current_season(system)
    print("    Current season: " + season["name"])

    first_md = int(season['first_matchday'])
    last_md = int(season['last_matchday'])

    while True:
        response = input(f"❓ Please enter a matchday number between {first_md} and {last_md} for which you want to update the database (0 for pre-season): ").strip().lower()
        try:
            matchday = int(response)
            if first_md <= matchday <= last_md:
                break
            elif matchday == 0:
                break
            else:
                print(f"❌ Matchday must be between {first_md} and {last_md}.")
        except ValueError:
            print("❌ Invalid input. Please enter a whole number.")

    if matchday == 0:
        pre_season(system, season)
    else:
        fill_database(system, matchday, season)


if __name__ == "__main__":
    main()