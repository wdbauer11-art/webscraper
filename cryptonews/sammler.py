"""Der eigentliche Ablauf: Quellen abfragen -> neue Artikel speichern -> Volltexte laden -> analysieren."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from . import analyse, config
from .datenbank import Datenbank
from .netz import Client, domain_von
from .quellen import Kandidat, QuellenErgebnis, hole_quelle, hole_suche
from .volltext import lade_domain


class _OhneFortschritt:
    def add_task(self, *args, **kwargs):
        return 0

    def advance(self, *args, **kwargs):
        pass


@dataclass
class Lauf:
    quellen: list[tuple[str, str, int, int]] = field(default_factory=list)   # name, status, gefunden, neu
    neue_ids: list[int] = field(default_factory=list)
    volltext: Counter = field(default_factory=Counter)
    anfragen: Counter = field(default_factory=Counter)


def _zusammenfuehren(kandidaten: list[Kandidat]) -> dict[str, Kandidat]:
    """Derselbe Link aus Feed + Sitemap -> ein Kandidat mit allen Infos."""
    gesamt: dict[str, Kandidat] = {}
    for k in kandidaten:
        alt = gesamt.get(k.link)
        if alt is None:
            gesamt[k.link] = k
            continue
        alt.titel = alt.titel or k.titel
        alt.datum = alt.datum or k.datum
        alt.autor = alt.autor or k.autor
        alt.zusammenfassung = alt.zusammenfassung or k.zusammenfassung
        if len(k.feed_text) > len(alt.feed_text):
            alt.feed_text = k.feed_text
        alt.tags = list(dict.fromkeys(alt.tags + k.tags))
        if alt.herkunft == "sitemap" and k.herkunft != "sitemap":
            alt.herkunft = k.herkunft
    return gesamt


def _speichern(db: Datenbank, ergebnisse: list[QuellenErgebnis]) -> tuple[list[int], list[tuple]]:
    gesamt = _zusammenfuehren([k for e in ergebnisse for k in e.kandidaten])
    bekannt = db.bekannte_links()
    neue = [k for link, k in gesamt.items() if link not in bekannt]
    ids = db.neue_einfuegen(neue)

    gefunden = Counter(k.quelle for k in gesamt.values())
    neu = Counter(k.quelle for k in neue)
    uebersicht = [(e.name, e.status, gefunden[e.name], neu[e.name])
                  for e in sorted(ergebnisse, key=lambda e: -neu[e.name])]
    return ids, uebersicht


def lade_volltexte(db: Datenbank, client: Client, limit: int, ids: list[int] | None = None,
                   fortschritt=None) -> Counter:
    fortschritt = fortschritt or _OhneFortschritt()
    offen = db.ausstehende(limit, ids)
    if not offen:
        return Counter()
    nach_domain: dict[str, list] = defaultdict(list)
    for row in offen:
        nach_domain[domain_von(row["link"])].append((row["id"], row["link"]))

    aufgabe = fortschritt.add_task(f"Volltexte von {len(nach_domain)} Websites", total=len(offen))
    ergebnisse = []
    with ThreadPoolExecutor(max_workers=min(12, len(nach_domain))) as pool:
        auftraege = [pool.submit(lade_domain, client, liste, lambda: fortschritt.advance(aufgabe))
                     for liste in nach_domain.values()]
        for f in as_completed(auftraege):
            ergebnisse.extend(f.result())

    statistik = Counter()
    for artikel_id, grund, daten in ergebnisse:
        statistik[db.volltext_ergebnis(artikel_id, grund, daten)] += 1
    db.commit()
    return statistik


def analysiere(db: Datenbank, erkenner: analyse.CoinErkenner) -> int:
    zeilen = db.zu_analysieren()
    with db.con:
        for r in zeilen:
            text = f"{r['zusammenfassung']}\n{r['volltext']}"
            coins = erkenner.finde(r["titel"], text)
            db.speichere_analyse(r["id"], coins,
                                 analyse.stimmung(r["titel"], r["volltext"] or r["zusammenfassung"]),
                                 analyse.ist_krypto(r["titel"], text, coins))
    return len(zeilen)


def _parallel(funktion, quellen, fortschritt, beschreibung) -> list[QuellenErgebnis]:
    aufgabe = fortschritt.add_task(beschreibung, total=len(quellen))
    ergebnisse = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        for f in as_completed([pool.submit(funktion, q) for q in quellen]):
            ergebnisse.append(f.result())
            fortschritt.advance(aufgabe)
    return ergebnisse


def sammle(db: Datenbank, client: Client, erkenner: analyse.CoinErkenner, *,
           quellen: list[config.Quelle] | None = None, seiten: int = 1, sitemaps: bool = True,
           volltext: bool = True, max_volltext: int = 300, fortschritt=None) -> Lauf:
    fortschritt = fortschritt or _OhneFortschritt()
    quellen = quellen or config.QUELLEN

    ergebnisse = _parallel(lambda q: hole_quelle(client, q, seiten, sitemaps), quellen, fortschritt,
                           f"Feeds & Sitemaps von {len(quellen)} Quellen")
    lauf = Lauf()
    lauf.neue_ids, lauf.quellen = _speichern(db, ergebnisse)
    db.speichere_quellen_status(lauf.quellen)

    if volltext:
        lauf.volltext = lade_volltexte(db, client, max_volltext, fortschritt=fortschritt)
    analysiere(db, erkenner)
    db.speichere_client_zustand(client)
    lauf.anfragen = Counter(client.statistik)
    return lauf


def tiefensuche(db: Datenbank, client: Client, erkenner: analyse.CoinErkenner, begriff: str, *,
                volltext: bool = True, max_volltext: int = 150, fortschritt=None) -> Lauf:
    """Durchsucht die Such- und Themen-Feeds aller Quellen nach einem Begriff."""
    fortschritt = fortschritt or _OhneFortschritt()
    quellen = [q for q in config.QUELLEN if q.suche or q.tag]
    ergebnisse = _parallel(lambda q: hole_suche(client, q, begriff), quellen, fortschritt,
                           f"Suche in {len(quellen)} Quellen")

    woerter = [w.lower() for w in re.findall(r"\w+", begriff) if len(w) >= 2] or [begriff.lower()]
    for e in ergebnisse:   # nur behalten, was wirklich zum Suchbegriff passt
        e.kandidaten = [k for k in e.kandidaten if any(
            w in f"{k.titel} {k.zusammenfassung} {k.feed_text} {' '.join(k.tags)}".lower() for w in woerter)]

    lauf = Lauf()
    lauf.neue_ids, lauf.quellen = _speichern(db, ergebnisse)
    if volltext and lauf.neue_ids:
        lauf.volltext = lade_volltexte(db, client, max_volltext, ids=lauf.neue_ids, fortschritt=fortschritt)
    analysiere(db, erkenner)
    db.speichere_client_zustand(client)
    lauf.anfragen = Counter(client.statistik)
    return lauf
