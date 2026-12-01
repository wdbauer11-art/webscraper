"""Kommandozeile des Krypto-News-Scrapers."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, MofNCompleteColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.table import Table
from rich.text import Text

from . import analyse, bericht, config
from .datenbank import Datenbank, seit_iso
from .netz import Client
from .sammler import Lauf, analysiere, sammle, tiefensuche

console = Console(highlight=False)

BEISPIELE = """
Beispiele:
  py crypto_news.py                          News sammeln (wie 'sammeln')
  py crypto_news.py sammeln --tief           zusätzlich ältere Feed-Seiten durchgehen
  py crypto_news.py liste --coin SOL         neueste Solana-News
  py crypto_news.py suchen etf zulassung     Volltextsuche im Archiv
  py crypto_news.py tiefensuche "solana"     alle Quellen gezielt nach einem Thema durchsuchen
  py crypto_news.py lesen 123                Artikel 123 komplett lesen
  py crypto_news.py trends                   Coin-Trends, Marktstimmung, Top-Storys
  py crypto_news.py beobachten --alarm hack  alle 15 Min. prüfen, Alarm bei "hack"
  py crypto_news.py bericht --oeffnen        HTML-Bericht erstellen und öffnen
  py crypto_news.py export --format json     Archiv exportieren
  py crypto_news.py status                   Archiv- und Quellenstatus
"""


# ---------- Darstellung ----------

def zeit(iso: str | None) -> str:
    try:
        dt = datetime.fromisoformat(iso).astimezone()
    except (TypeError, ValueError):
        return "--"
    return dt.strftime("%d.%m. %H:%M" if dt.year == datetime.now().year else "%d.%m.%y %H:%M")


def stimmung_text(wert: float) -> Text:
    label = analyse.stimmung_label(wert)
    if label == "bullish":
        return Text(f"▲ {wert:+.2f}", style="green")
    if label == "bearish":
        return Text(f"▼ {wert:+.2f}", style="red")
    return Text(f"● {wert:+.2f}", style="dim")


def prozent(wert: float | None) -> Text:
    if wert is None:
        return Text("–", style="dim")
    return Text(f"{wert:+.1f} %".replace(".", ","), style="green" if wert > 0 else "red" if wert < 0 else "dim")


def euro(wert: float | None) -> str:
    if wert is None:
        return "–"
    stellen = 2 if wert >= 1 else (4 if wert >= 0.01 else 6)
    return f"{wert:,.{stellen}f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def markiere(ausschnitt: str) -> Text:
    text = Text(style="dim")
    for i, teil in enumerate(re.split(r"\[\[|\]\]", ausschnitt)):
        text.append(teil, style="bold yellow" if i % 2 else None)
    return text


def artikel_tabelle(zeilen: list[dict], titel: str | None = None, ausschnitte: bool = False) -> Table:
    t = Table(title=titel, title_justify="left", expand=True, show_lines=ausschnitte, title_style="bold")
    t.add_column("ID", justify="right", style="dim", no_wrap=True)
    t.add_column("Zeit", no_wrap=True)
    t.add_column("Quelle", style="cyan", no_wrap=True, max_width=16)
    t.add_column("Titel", ratio=1)
    t.add_column("Coins", style="yellow", max_width=16)
    t.add_column("Stimmung", no_wrap=True)
    for z in zeilen:
        titel_text = Text(z["titel"] or "(ohne Titel)")
        if ausschnitte and z.get("ausschnitt"):
            titel_text.append("\n")
            titel_text.append_text(markiere(z["ausschnitt"]))
        t.add_row(str(z["id"]), zeit(z["datum"]), Text(z["quelle"]), titel_text, Text(z["coins"]),
                  stimmung_text(z["stimmung"]))
    return t


def fortschritt() -> Progress:
    return Progress(SpinnerColumn(), TextColumn("{task.description}"), BarColumn(), MofNCompleteColumn(),
                    TimeElapsedColumn(), console=console, transient=True)


def zeige_lauf(lauf: Lauf, dauer: float, titel: str = "Quellen") -> None:
    t = Table(title=titel, title_justify="left", title_style="bold")
    t.add_column("Quelle", style="cyan")
    t.add_column("Status")
    t.add_column("gefunden", justify="right")
    t.add_column("neu", justify="right", style="green")
    for name, status, gefunden, neu in lauf.quellen:
        stil = "" if status.startswith(("ok", "unverändert", "Suche ok", "Tag ok")) else "yellow"
        t.add_row(name, Text(status, style=stil), str(gefunden), str(neu) if neu else "")
    console.print(t)

    v = lauf.volltext
    if v:
        teile = [f"[green]{v['seite']}[/] Artikelseiten geladen"]
        if v["feed"]:
            teile.append(f"{v['feed']}× war der Feed-Text schon vollständig")
        if v["ohne"]:
            teile.append(f"{v['ohne']} ohne Volltext (Paywall/blockiert)")
        if v["ausstehend"] + v["fehler"]:
            teile.append(f"{v['ausstehend'] + v['fehler']} beim nächsten Lauf")
        console.print("Volltexte: " + ", ".join(teile))
    a = lauf.anfragen
    extras = ", ".join(f"{k}: {n}" for k, n in sorted(a.items()) if k != "anfragen")
    console.print(f"[dim]{a['anfragen']} Anfragen in {dauer:.0f} s{(' · ' + extras) if extras else ''}[/]")
    console.print(f"[bold]{len(lauf.neue_ids)} neue Artikel[/] im Archiv gespeichert.\n")


# ---------- Hilfen ----------

def neuer_client(db: Datenbank, args) -> Client:
    pausen, cache = db.lade_client_zustand()
    return Client(pause=args.pause, pausen=pausen, http_cache=cache)


def waehle_quellen(namen: list[str] | None) -> list[config.Quelle]:
    if not namen:
        return config.QUELLEN
    gewuenscht = {n.lower() for n in namen}
    auswahl = [q for q in config.QUELLEN if q.name.lower() in gewuenscht]
    if not auswahl:
        console.print(f"[red]Unbekannte Quelle.[/] Verfügbar: {', '.join(q.name for q in config.QUELLEN)}")
        sys.exit(1)
    return auswahl


def erkenner() -> analyse.CoinErkenner:
    return analyse.CoinErkenner(analyse.lade_coins()[0])


# ---------- Befehle ----------

def cmd_sammeln(args, db: Datenbank) -> None:
    client = neuer_client(db, args)
    start = time.monotonic()
    with fortschritt() as p:
        lauf = sammle(db, client, erkenner(), quellen=waehle_quellen(args.quelle),
                      seiten=5 if args.tief else args.seiten, sitemaps=not args.ohne_sitemaps,
                      volltext=not args.ohne_volltext, max_volltext=args.max_volltext, fortschritt=p)
    zeige_lauf(lauf, time.monotonic() - start)
    if lauf.neue_ids and args.anzeigen:
        zeilen = db.artikel(ids=lauf.neue_ids, limit=args.anzeigen, nur_krypto=True)
        console.print(artikel_tabelle(zeilen, f"Neueste von {len(lauf.neue_ids)} neuen Artikeln"))


def cmd_analysieren(args, db: Datenbank) -> None:
    db.alle_neu_analysieren()
    with console.status("Analysiere alle Artikel neu …"):
        anzahl = analysiere(db, erkenner())
    console.print(f"{anzahl} Artikel neu analysiert (Coins, Stimmung, Krypto-Relevanz).")


def cmd_liste(args, db: Datenbank) -> None:
    zeilen = db.artikel(seit=seit_iso(args.stunden), coin=args.coin, quelle=args.quelle,
                        stimmung=args.stimmung, limit=args.anzahl, nur_krypto=not args.alle)
    if not zeilen:
        console.print("Keine Artikel gefunden. Tipp: erst [bold]sammeln[/] ausführen.")
        return
    console.print(artikel_tabelle(zeilen, f"Neueste Artikel (letzte {args.stunden:g} h)"))


def cmd_suchen(args, db: Datenbank) -> None:
    zeilen = db.suche(args.begriffe, seit=seit_iso(args.stunden), coin=args.coin, quelle=args.quelle,
                      stimmung=args.stimmung, limit=args.anzahl, neueste_zuerst=args.neueste)
    if not zeilen:
        console.print(f"Keine Treffer für [bold]{' '.join(args.begriffe)}[/] im Archiv. "
                      "Tipp: [bold]tiefensuche[/] durchsucht direkt die News-Seiten.")
        return
    console.print(artikel_tabelle(zeilen, f"Treffer für „{' '.join(args.begriffe)}“", ausschnitte=True))
    console.print("[dim]Artikel lesen: py crypto_news.py lesen <ID>[/]")


def cmd_tiefensuche(args, db: Datenbank) -> None:
    begriff = " ".join(args.begriff)
    client = neuer_client(db, args)
    start = time.monotonic()
    with fortschritt() as p:
        lauf = tiefensuche(db, client, erkenner(), begriff, volltext=not args.ohne_volltext,
                           max_volltext=args.max_volltext, fortschritt=p)
    zeige_lauf(lauf, time.monotonic() - start, f"Tiefensuche „{begriff}“")
    zeilen = db.suche(begriff.split(), limit=args.anzahl, neueste_zuerst=not args.relevanz)
    if zeilen:
        art = "Beste" if args.relevanz else "Neueste"
        console.print(artikel_tabelle(zeilen, f"{art} Treffer im gesamten Archiv für „{begriff}“",
                                      ausschnitte=True))
        console.print("[dim]Artikel lesen: py crypto_news.py lesen <ID>[/]")
    else:
        console.print("Keine passenden Artikel gefunden.")


def cmd_lesen(args, db: Datenbank) -> None:
    a = db.hole(args.id)
    if not a:
        console.print(f"[red]Artikel {args.id} nicht gefunden.[/]")
        return
    meta = Text()
    meta.append(f"{zeit(a['datum'])} · {a['quelle']}", style="cyan")
    if a["autor"]:
        meta.append(f" · {a['autor']}")
    meta.append(" · ")
    meta.append_text(stimmung_text(a["stimmung"]))
    if a["coins"]:
        meta.append(f" · {a['coins']}", style="yellow")
    meta.append(f"\n{a['link']}", style="dim underline")
    text = a["volltext"] or a["zusammenfassung"] or "(kein Text vorhanden)"
    hinweis = {"seite": "Volltext (Artikelseite)", "feed": "Volltext (aus dem Feed)",
               "ohne": "nur Zusammenfassung", "ausstehend": "Volltext wird beim nächsten Sammeln geladen"}
    console.print(Panel(meta, title=Text(a["titel"] or "(ohne Titel)", style="bold"), title_align="left"))
    console.print(Text(text))
    console.print(f"\n[dim]{hinweis.get(a['volltext_status'], '')} · {len(text):,} Zeichen[/]".replace(",", "."))
    if args.browser:
        webbrowser.open(a["link"])


def cmd_trends(args, db: Datenbank) -> None:
    coins, stand = analyse.lade_coins(max_alter_minuten=15)
    d = analyse.trends(db, args.stunden, coins, stand, nur_krypto=not args.alle)
    m = d["markt"]
    if not m["anzahl"]:
        console.print("Keine Artikel im Zeitraum. Tipp: erst [bold]sammeln[/] ausführen.")
        return

    kopf = Text()
    kopf.append(f"{m['anzahl']} Artikel aus {len(m['quellen'])} Quellen · Marktstimmung ")
    kopf.append_text(stimmung_text(m["stimmung"]))
    kopf.append(f"  ({analyse.stimmung_label(m['stimmung'])})\n")
    kopf.append(f"▲ {m['bullish']} bullish", style="green")
    kopf.append(f"   ● {m['neutral']} neutral   ", style="dim")
    kopf.append(f"▼ {m['bearish']} bearish", style="red")
    console.print(Panel(kopf, title=f"Krypto-Trends – letzte {args.stunden:g} Stunden", title_align="left"))

    t = Table(title="Meistgenannte Coins", title_justify="left", title_style="bold")
    for spalte, rechts in [("Coin", False), ("Kurs", True), ("24 h", True), ("Artikel", True),
                           ("davon Titel", True), ("vs. davor", True), ("Stimmung", False)]:
        t.add_column(spalte, justify="right" if rechts else "left", no_wrap=True)
    for c in d["coins"][: args.anzahl]:
        if c["vorher"] is None:
            trend = Text("–", style="dim")
        else:
            trend = prozent(c["veraenderung"]) if c["vorher"] else Text("neu", style="dim")
        t.add_row(Text(f"{c['symbol']} ", style="bold yellow").append(c["name"], style="dim"),
                  euro(c["preis"]), prozent(c["aenderung_24h"]), str(c["artikel"]), str(c["im_titel"]),
                  trend, stimmung_text(c["stimmung"]))
    console.print(t)

    storys = [s for s in d["storys"] if s["anzahl_quellen"] >= 2][:10]
    if storys:
        s_tab = Table(title="Top-Storys (mehrere Quellen berichten)", title_justify="left",
                      title_style="bold", expand=True)
        s_tab.add_column("Quellen", justify="right", no_wrap=True)
        s_tab.add_column("Story", ratio=1)
        s_tab.add_column("Seit", no_wrap=True)
        s_tab.add_column("Stimmung", no_wrap=True)
        for s in storys:
            story = Text(s["titel"])
            story.append("\n" + ", ".join(s["quellen"]), style="dim cyan")
            s_tab.add_row(str(s["anzahl_quellen"]), story, zeit(s["erste"]), stimmung_text(s["stimmung"]))
        console.print(s_tab)
    if d["vergleich_ab"]:
        console.print(f"[dim]„vs. davor“ (Vergleich mit den {args.stunden:g} h davor) ist ab "
                      f"{zeit(d['vergleich_ab'])} verfügbar – so lange braucht das Archiv Verlauf.[/]")
    console.print("[dim]Stimmung = einfache Wortlisten-Analyse, keine Anlageberatung.[/]")


def _alarm_treffer(a: dict, alarme: list[str]) -> list[str]:
    text = f"{a['titel']} {a['zusammenfassung']} {a.get('volltext', '')}".lower()
    coins = set(a["coins"].split(", "))
    return [w for w in alarme if w in text or w.upper() in coins]


def cmd_beobachten(args, db: Datenbank) -> None:
    intervall = max(5.0, args.intervall)
    alarme = [w.lower() for w in (args.alarm or [])]
    client = neuer_client(db, args)
    quellen = waehle_quellen(args.quelle)
    console.print(Panel(
        f"Prüfe alle {intervall:g} Minuten {len(quellen)} Quellen auf neue Artikel.\n"
        + (f"Alarm bei: [bold red]{', '.join(alarme)}[/] (wird auch in {config.ALARM_LOG.name} gespeichert)\n"
           if alarme else "")
        + "Beenden mit [bold]Strg+C[/].", title="Beobachten", title_align="left"))

    runde = 0
    while True:
        runde += 1
        client.gesperrt.clear()
        client.statistik.clear()
        with fortschritt() as p:
            lauf = sammle(db, client, erkenner(), quellen=quellen, max_volltext=args.max_volltext,
                          fortschritt=p)
        uhr = datetime.now().strftime("%H:%M")
        neue = sorted(db.artikel(ids=lauf.neue_ids, mit_volltext=True, nur_krypto=True),
                      key=lambda a: a["datum"])
        if runde == 1:
            console.print(f"[dim]{uhr}[/] Start: {len(neue)} neue Artikel ins Archiv übernommen.")
            neue = [a for a in neue if _alarm_treffer(a, alarme)] if alarme else []
        elif not neue:
            console.print(f"[dim]{uhr} keine neuen Artikel[/]")

        for a in neue:
            treffer = _alarm_treffer(a, alarme) if alarme else []
            zeile = Text()
            if treffer:
                zeile.append(f" ALARM: {', '.join(treffer)} ", style="bold white on red")
                zeile.append(" ")
                console.bell()
                with config.ALARM_LOG.open("a", encoding="utf-8") as log:
                    log.write(f"{datetime.now():%Y-%m-%d %H:%M}\t{', '.join(treffer)}\t{a['quelle']}\t"
                              f"{a['titel']}\t{a['link']}\n")
            zeile.append(f"{zeit(a['datum'])}  ", style="dim")
            zeile.append(f"{a['quelle']:<16} ", style="cyan")
            zeile.append(a["titel"] or "(ohne Titel)", style="bold" if treffer else None)
            if a["coins"]:
                zeile.append(f"  [{a['coins']}]", style="yellow")
            zeile.append("  ")
            zeile.append_text(stimmung_text(a["stimmung"]))
            zeile.append(f"  #{a['id']}", style="dim")
            console.print(zeile)

        naechste = datetime.now() + timedelta(minutes=intervall)
        console.print(f"[dim]Nächster Durchlauf um {naechste:%H:%M} – Strg+C zum Beenden[/]")
        time.sleep(intervall * 60)


def cmd_bericht(args, db: Datenbank) -> None:
    coins, stand = analyse.lade_coins(max_alter_minuten=15)
    d = analyse.trends(db, args.stunden, coins, stand, nur_krypto=not args.alle)
    if not d["artikel"]:
        console.print("Keine Artikel im Zeitraum. Tipp: erst [bold]sammeln[/] ausführen.")
        return
    datei = Path(args.datei) if args.datei else config.DATEN / "bericht.html"
    datei.parent.mkdir(parents=True, exist_ok=True)
    datei.write_text(bericht.erzeuge(d), encoding="utf-8")
    console.print(f"Bericht gespeichert: [bold]{datei}[/] ({len(d['artikel'])} Artikel)")
    if args.oeffnen:
        webbrowser.open(datei.resolve().as_uri())


def cmd_export(args, db: Datenbank) -> None:
    filter_ = dict(seit=seit_iso(args.stunden), coin=args.coin, quelle=args.quelle, stimmung=args.stimmung,
                   mit_volltext=args.mit_volltext, nur_krypto=not args.alle)
    if args.suche:
        zeilen = db.suche(args.suche, limit=1_000_000, **filter_)
    else:
        zeilen = db.artikel(**filter_)
    felder = ["id", "datum", "quelle", "sprache", "titel", "coins", "stimmung", "autor",
              "zusammenfassung", "link"] + (["volltext"] if args.mit_volltext else [])
    daten = [{f: z.get(f) for f in felder} for z in zeilen]
    datei = Path(args.datei) if args.datei else config.DATEN / f"export.{args.format}"
    datei.parent.mkdir(parents=True, exist_ok=True)
    if args.format == "json":
        datei.write_text(json.dumps(daten, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        with datei.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=felder, delimiter=";")
            w.writeheader()
            for z in daten:
                z["stimmung"] = str(z["stimmung"]).replace(".", ",")   # deutsches Excel
                w.writerow(z)
    console.print(f"{len(daten)} Artikel exportiert nach [bold]{datei}[/]")


def cmd_status(args, db: Datenbank) -> None:
    st = db.statistik()
    g = st["gesamt"]
    if not g["artikel"]:
        console.print("Das Archiv ist noch leer. Starte mit: [bold]py crypto_news.py sammeln[/]")
        return
    voll = (g["seite"] or 0) + (g["feed"] or 0)
    groesse = db.pfad.stat().st_size / 1024 / 1024
    console.print(Panel(
        f"[bold]{g['artikel']}[/] Artikel aus {g['quellen']} Quellen · {zeit(g['aelteste'])} bis {zeit(g['neueste'])}\n"
        f"Volltext: {voll} ({voll / g['artikel'] * 100:.0f} %) · ausstehend: {g['ausstehend'] or 0} · "
        f"nur Zusammenfassung: {g['ohne'] or 0}\nDatenbank: {db.pfad} ({groesse:.1f} MB)",
        title="Archiv", title_align="left"))

    status = db.quellen_status()
    t = Table(title="Quellen", title_justify="left", title_style="bold")
    for spalte in ["Quelle", "Artikel", "24 h", "Volltext", "neuester", "letzter Abruf", "Status"]:
        t.add_column(spalte, justify="right" if spalte in ("Artikel", "24 h", "Volltext") else "left")
    bekannt = {q["quelle"]: q for q in st["pro_quelle"]}
    for q in config.QUELLEN:
        z = bekannt.get(q.name, {"artikel": 0, "letzte_24h": 0, "mit_volltext": 0, "neueste": None})
        s = status.get(q.name, {})
        anteil = f"{(z['mit_volltext'] or 0) / z['artikel'] * 100:.0f} %" if z["artikel"] else "–"
        t.add_row(q.name, str(z["artikel"]), str(z["letzte_24h"] or 0), anteil, zeit(z["neueste"]),
                  zeit(s.get("letzter_abruf")), Text(s.get("status", "–"),
                                                     style="" if s.get("status", "").startswith(("ok", "unv")) else "yellow"))
    console.print(t)

    pausen = db.pausen()
    if pausen:
        console.print("[yellow]Pausierte Websites (haben 'zu viele Anfragen' gemeldet):[/]")
        for p in pausen:
            console.print(f"  {p['domain']} bis {datetime.fromtimestamp(p['bis']):%H:%M}")


# ---------- Argumente ----------

def _filter_argumente(p: argparse.ArgumentParser, stunden: float | None) -> None:
    p.add_argument("--stunden", type=float, default=stunden,
                   help=f"nur Artikel der letzten X Stunden (Standard: {stunden or 'alle'})")
    p.add_argument("--coin", help="nur Artikel zu einem Coin, z. B. BTC, ETH, SOL")
    p.add_argument("--quelle", nargs="+", help="nur bestimmte Quellen")
    p.add_argument("--stimmung", choices=["bullish", "neutral", "bearish"])


def baue_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="crypto_news.py", description="Krypto-News-Scraper: sammelt, analysiert und durchsucht Krypto-News.",
        epilog=BEISPIELE, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--pause", type=float, default=config.PAUSE_PRO_DOMAIN,
                   help=f"Sekunden zwischen Anfragen an dieselbe Website (Standard: {config.PAUSE_PRO_DOMAIN})")
    sub = p.add_subparsers(dest="befehl", metavar="BEFEHL")

    s = sub.add_parser("sammeln", help="News aller Quellen holen, Volltexte laden, analysieren")
    s.add_argument("--seiten", type=int, default=1, help="so viele Feed-Seiten pro Quelle (ältere Artikel)")
    s.add_argument("--tief", action="store_true", help="Abkürzung für --seiten 5")
    s.add_argument("--ohne-sitemaps", action="store_true", help="News-Sitemaps nicht abfragen")
    s.add_argument("--ohne-volltext", action="store_true", help="keine Artikelseiten laden (schneller)")
    s.add_argument("--max-volltext", type=int, default=300, help="max. Artikelseiten pro Lauf (Standard: 300)")
    s.add_argument("--quelle", nargs="+", help="nur bestimmte Quellen")
    s.add_argument("--anzeigen", type=int, default=20, help="so viele neue Artikel anzeigen")

    s = sub.add_parser("liste", help="neueste Artikel aus dem Archiv anzeigen")
    _filter_argumente(s, 24)
    s.add_argument("--anzahl", type=int, default=30)
    s.add_argument("--alle", action="store_true", help="auch Artikel ohne Krypto-Bezug (KI, Tech, ...)")

    s = sub.add_parser("suchen", help="Volltextsuche im Archiv")
    s.add_argument("begriffe", nargs="+", help='Suchwörter; Profi: "spot etf" OR solana NOT meme')
    _filter_argumente(s, None)
    s.add_argument("--anzahl", type=int, default=20)
    s.add_argument("--neueste", action="store_true", help="nach Datum statt Relevanz sortieren")

    s = sub.add_parser("tiefensuche", help="Such- und Themen-Feeds aller Quellen nach einem Begriff durchsuchen")
    s.add_argument("begriff", nargs="+")
    s.add_argument("--ohne-volltext", action="store_true")
    s.add_argument("--max-volltext", type=int, default=150)
    s.add_argument("--anzahl", type=int, default=25)
    s.add_argument("--relevanz", action="store_true", help="nach Relevanz statt Datum sortieren")

    s = sub.add_parser("lesen", help="einen Artikel komplett anzeigen")
    s.add_argument("id", type=int)
    s.add_argument("--browser", action="store_true", help="zusätzlich im Browser öffnen")

    s = sub.add_parser("trends", help="Coin-Trends, Marktstimmung und Top-Storys")
    s.add_argument("--stunden", type=float, default=24)
    s.add_argument("--anzahl", type=int, default=15, help="so viele Coins anzeigen")
    s.add_argument("--alle", action="store_true", help="auch Artikel ohne Krypto-Bezug")

    s = sub.add_parser("beobachten", help="regelmäßig sammeln und neue Artikel live anzeigen")
    s.add_argument("--intervall", type=float, default=15, help="Minuten zwischen den Durchläufen (min. 5)")
    s.add_argument("--alarm", nargs="+", help="Alarm bei diesen Wörtern oder Coins, z. B. hack ETF SOL")
    s.add_argument("--quelle", nargs="+")
    s.add_argument("--max-volltext", type=int, default=100)

    s = sub.add_parser("bericht", help="HTML-Bericht erzeugen")
    s.add_argument("--stunden", type=float, default=24)
    s.add_argument("--datei", help="Zieldatei (Standard: daten/bericht.html)")
    s.add_argument("--oeffnen", action="store_true", help="Bericht danach im Browser öffnen")
    s.add_argument("--alle", action="store_true", help="auch Artikel ohne Krypto-Bezug")

    s = sub.add_parser("export", help="Archiv als CSV oder JSON exportieren")
    _filter_argumente(s, None)
    s.add_argument("--alle", action="store_true", help="auch Artikel ohne Krypto-Bezug")
    s.add_argument("--suche", nargs="+", help="nur Treffer dieser Volltextsuche")
    s.add_argument("--format", choices=["csv", "json"], default="csv")
    s.add_argument("--mit-volltext", action="store_true")
    s.add_argument("--datei")

    sub.add_parser("status", help="Archiv- und Quellenstatus anzeigen")
    sub.add_parser("analysieren", help="alle Artikel neu analysieren (nach Änderungen an den Wortlisten)")
    return p


BEFEHLE = {
    "sammeln": cmd_sammeln, "liste": cmd_liste, "suchen": cmd_suchen, "tiefensuche": cmd_tiefensuche,
    "analysieren": cmd_analysieren,
    "lesen": cmd_lesen, "trends": cmd_trends, "beobachten": cmd_beobachten, "bericht": cmd_bericht,
    "export": cmd_export, "status": cmd_status,
}


def main(argv: list[str] | None = None) -> None:
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass
    argv = sys.argv[1:] if argv is None else argv
    parser = baue_parser()
    args = parser.parse_args(argv)
    if not args.befehl:                       # ohne Befehl -> sammeln
        args = parser.parse_args([*argv, "sammeln"])

    db = Datenbank()
    try:
        BEFEHLE[args.befehl](args, db)
    except KeyboardInterrupt:
        console.print("\n[yellow]Beendet.[/]")
    finally:
        db.schliessen()
