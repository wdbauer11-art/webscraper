"""SQLite-Archiv mit Volltextsuche (FTS5)."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config
from .quellen import Kandidat, kuerze

SCHEMA = """
CREATE TABLE IF NOT EXISTS artikel (
    id                INTEGER PRIMARY KEY,
    link              TEXT NOT NULL UNIQUE,
    quelle            TEXT NOT NULL,
    sprache           TEXT NOT NULL DEFAULT 'en',
    titel             TEXT NOT NULL DEFAULT '',
    datum             TEXT NOT NULL,
    autor             TEXT NOT NULL DEFAULT '',
    zusammenfassung   TEXT NOT NULL DEFAULT '',
    volltext          TEXT NOT NULL DEFAULT '',
    volltext_status   TEXT NOT NULL DEFAULT 'ausstehend',  -- seite | feed | ausstehend | ohne
    volltext_versuche INTEGER NOT NULL DEFAULT 0,
    tags              TEXT NOT NULL DEFAULT '',
    coins             TEXT NOT NULL DEFAULT '',
    stimmung          REAL NOT NULL DEFAULT 0,
    herkunft          TEXT NOT NULL DEFAULT 'feed',
    gefunden_am       TEXT NOT NULL,
    analysiert        INTEGER NOT NULL DEFAULT 0,
    krypto            INTEGER NOT NULL DEFAULT 1                -- 0 = Thema ohne Krypto-Bezug
);
CREATE INDEX IF NOT EXISTS idx_artikel_datum  ON artikel(datum);
CREATE INDEX IF NOT EXISTS idx_artikel_quelle ON artikel(quelle, datum);
CREATE INDEX IF NOT EXISTS idx_artikel_status ON artikel(volltext_status);
CREATE INDEX IF NOT EXISTS idx_artikel_analyse ON artikel(analysiert);

CREATE TABLE IF NOT EXISTS artikel_coins (
    artikel_id INTEGER NOT NULL REFERENCES artikel(id) ON DELETE CASCADE,
    coin       TEXT NOT NULL,
    im_titel   INTEGER NOT NULL,
    anzahl     INTEGER NOT NULL,
    PRIMARY KEY (artikel_id, coin)
);
CREATE INDEX IF NOT EXISTS idx_coins_coin ON artikel_coins(coin);

CREATE TABLE IF NOT EXISTS http_cache (url TEXT PRIMARY KEY, etag TEXT, last_modified TEXT);
CREATE TABLE IF NOT EXISTS domain_pausen (domain TEXT PRIMARY KEY, bis REAL NOT NULL);
CREATE TABLE IF NOT EXISTS quellen_status (
    name TEXT PRIMARY KEY, letzter_abruf TEXT, status TEXT, gefunden INTEGER, neu INTEGER
);

CREATE VIRTUAL TABLE IF NOT EXISTS artikel_fts USING fts5(
    titel, zusammenfassung, volltext,
    content='artikel', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS artikel_ai AFTER INSERT ON artikel BEGIN
    INSERT INTO artikel_fts(rowid, titel, zusammenfassung, volltext)
    VALUES (new.id, new.titel, new.zusammenfassung, new.volltext);
END;
CREATE TRIGGER IF NOT EXISTS artikel_ad AFTER DELETE ON artikel BEGIN
    INSERT INTO artikel_fts(artikel_fts, rowid, titel, zusammenfassung, volltext)
    VALUES ('delete', old.id, old.titel, old.zusammenfassung, old.volltext);
END;
CREATE TRIGGER IF NOT EXISTS artikel_au AFTER UPDATE OF titel, zusammenfassung, volltext ON artikel BEGIN
    INSERT INTO artikel_fts(artikel_fts, rowid, titel, zusammenfassung, volltext)
    VALUES ('delete', old.id, old.titel, old.zusammenfassung, old.volltext);
    INSERT INTO artikel_fts(rowid, titel, zusammenfassung, volltext)
    VALUES (new.id, new.titel, new.zusammenfassung, new.volltext);
END;
"""

SPALTEN = ("a.id, a.link, a.quelle, a.sprache, a.titel, a.datum, a.autor, a.zusammenfassung, "
           "a.volltext_status, a.coins, a.stimmung, a.herkunft, a.krypto")


def seit_iso(stunden: float | None) -> str | None:
    if not stunden:
        return None
    zeit = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=stunden)
    return zeit.isoformat()


def fts_ausdruck(woerter: list[str]) -> str:
    """Normale Suchwörter -> sichere FTS5-Abfrage. Profi-Syntax (AND/OR/NOT/"..."/*) wird durchgereicht."""
    roh = " ".join(woerter).strip()
    if re.search(r'["*()]|\b(AND|OR|NOT|NEAR)\b', roh):
        return roh
    return " ".join('"' + w.replace('"', '""') + '"' for w in re.findall(r"[\w\-.]+", roh))


class Datenbank:
    def __init__(self, pfad: Path = config.DB_DATEI):
        pfad.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(pfad)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA foreign_keys=ON")
        self.con.executescript(SCHEMA)
        self._migrieren()
        self.pfad = pfad

    def _migrieren(self) -> None:
        """Ältere Archive auf den aktuellen Stand bringen."""
        spalten = {r[1] for r in self.con.execute("PRAGMA table_info(artikel)")}
        if "krypto" not in spalten:
            with self.con:
                self.con.execute("ALTER TABLE artikel ADD COLUMN krypto INTEGER NOT NULL DEFAULT 1")
                self.con.execute("UPDATE artikel SET analysiert = 0")

    def alle_neu_analysieren(self) -> None:
        with self.con:
            self.con.execute("UPDATE artikel SET analysiert = 0")

    def schliessen(self) -> None:
        self.con.close()

    # ---------- Einfügen ----------

    def bekannte_links(self) -> set[str]:
        return {r[0] for r in self.con.execute("SELECT link FROM artikel")}

    def neue_einfuegen(self, kandidaten: list[Kandidat]) -> list[int]:
        jetzt = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        ids = []
        with self.con:
            for k in kandidaten:
                if len(k.feed_text) >= config.MIN_FEED_VOLLTEXT:
                    status = "feed"
                elif k.seiten_laden:
                    status = "ausstehend"
                else:
                    status = "ohne"
                zeilen = self.con.execute(
                    """INSERT INTO artikel (link, quelle, sprache, titel, datum, autor, zusammenfassung,
                                            volltext, volltext_status, tags, herkunft, gefunden_am)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(link) DO NOTHING RETURNING id""",
                    (k.link, k.quelle, k.sprache, k.titel, k.datum or jetzt, k.autor,
                     k.zusammenfassung, k.feed_text, status, ", ".join(k.tags[:12]), k.herkunft, jetzt),
                ).fetchall()
                if zeilen:
                    ids.append(zeilen[0][0])
        return ids

    # ---------- Volltext ----------

    def ausstehende(self, limit: int, ids: list[int] | None = None) -> list[sqlite3.Row]:
        sql = "SELECT id, link FROM artikel WHERE volltext_status = 'ausstehend'"
        par: list = []
        if ids is not None:
            if not ids:
                return []
            sql += f" AND id IN ({','.join('?' * len(ids))})"
            par += ids
        sql += " ORDER BY datum DESC LIMIT ?"
        return self.con.execute(sql, [*par, limit]).fetchall()

    def volltext_ergebnis(self, artikel_id: int, grund: str, daten: dict | None) -> str:
        """Speichert das Ergebnis eines Volltext-Abrufs. Gibt den neuen Status zurück."""
        row = self.con.execute(
            "SELECT titel, autor, zusammenfassung, volltext, volltext_versuche, tags FROM artikel WHERE id=?",
            (artikel_id,)).fetchone()
        if row is None:
            return "fehler"

        if grund == "ok" and daten and len(daten["text"]) >= 200:
            if len(daten["text"]) > len(row["volltext"]):
                text, status = daten["text"], "seite"
            else:
                text, status = row["volltext"], "feed"
            tags = row["tags"] or ", ".join(daten["tags"][:12])
            self.con.execute(
                """UPDATE artikel SET volltext=?, volltext_status=?, titel=?, autor=?, tags=?,
                          zusammenfassung=?, analysiert=0 WHERE id=?""",
                (text, status, row["titel"] or daten["titel"], row["autor"] or daten["autor"], tags,
                 row["zusammenfassung"] or kuerze(text), artikel_id))
            return status

        if grund in ("pausiert", "http_429", "http_503"):   # später noch einmal versuchen
            return "ausstehend"
        endgueltig = grund in ("ok", "leer", "robots", "gesperrt", "http_401", "http_403",
                               "http_404", "http_410", "http_451")
        versuche = row["volltext_versuche"] + 1
        if endgueltig or versuche >= config.MAX_VOLLTEXT_VERSUCHE:
            status = "feed" if row["volltext"] else "ohne"
            self.con.execute("UPDATE artikel SET volltext_status=?, volltext_versuche=? WHERE id=?",
                             (status, versuche, artikel_id))
            return status
        self.con.execute("UPDATE artikel SET volltext_versuche=? WHERE id=?", (versuche, artikel_id))
        return "fehler"

    def commit(self) -> None:
        self.con.commit()

    # ---------- Analyse ----------

    def zu_analysieren(self) -> list[sqlite3.Row]:
        return self.con.execute(
            "SELECT id, titel, zusammenfassung, volltext FROM artikel WHERE analysiert = 0").fetchall()

    def speichere_analyse(self, artikel_id: int, coins: dict[str, dict], stimmung: float,
                          krypto: bool = True) -> None:
        sortiert = sorted(coins.items(), key=lambda kv: (not kv[1]["titel"], -kv[1]["anzahl"]))
        relevant = [s for s, t in sortiert if t["titel"] or t["anzahl"] >= 2]
        self.con.execute("DELETE FROM artikel_coins WHERE artikel_id=?", (artikel_id,))
        self.con.executemany("INSERT INTO artikel_coins VALUES (?, ?, ?, ?)",
                             [(artikel_id, s, int(t["titel"]), t["anzahl"]) for s, t in coins.items()])
        self.con.execute("UPDATE artikel SET coins=?, stimmung=?, krypto=?, analysiert=1 WHERE id=?",
                         (", ".join(relevant[:6]), stimmung, int(krypto), artikel_id))

    # ---------- Abfragen ----------

    @staticmethod
    def _filter(seit=None, bis=None, coin=None, quelle=None, stimmung=None, ids=None, nur_krypto=False):
        bed, par = (["a.krypto = 1"] if nur_krypto else []), []
        if seit:
            bed.append("a.datum >= ?")
            par.append(seit)
        if bis:
            bed.append("a.datum < ?")
            par.append(bis)
        if coin:
            bed.append("a.id IN (SELECT artikel_id FROM artikel_coins WHERE coin = ? "
                       "AND (im_titel = 1 OR anzahl >= 2))")
            par.append(coin.upper())
        if quelle:
            bed.append(f"LOWER(a.quelle) IN ({','.join('?' * len(quelle))})")
            par += [q.lower() for q in quelle]
        if stimmung == "bullish":
            bed.append("a.stimmung >= ?")
            par.append(config.STIMMUNG_SCHWELLE)
        elif stimmung == "bearish":
            bed.append("a.stimmung <= ?")
            par.append(-config.STIMMUNG_SCHWELLE)
        elif stimmung == "neutral":
            bed.append("a.stimmung > ? AND a.stimmung < ?")
            par += [-config.STIMMUNG_SCHWELLE, config.STIMMUNG_SCHWELLE]
        if ids is not None:
            bed.append(f"a.id IN ({','.join('?' * len(ids)) or 'NULL'})")
            par += list(ids)
        return bed, par

    def artikel(self, *, seit=None, bis=None, coin=None, quelle=None, stimmung=None, ids=None,
                limit=None, mit_volltext=False, nur_krypto=False) -> list[dict]:
        bed, par = self._filter(seit, bis, coin, quelle, stimmung, ids, nur_krypto)
        sql = f"SELECT {SPALTEN}{', a.volltext' if mit_volltext else ''} FROM artikel a"
        if bed:
            sql += " WHERE " + " AND ".join(bed)
        sql += " ORDER BY a.datum DESC"
        if limit:
            sql += " LIMIT ?"
            par.append(limit)
        return [dict(r) for r in self.con.execute(sql, par)]

    def suche(self, woerter: list[str], *, seit=None, coin=None, quelle=None, stimmung=None,
              limit=20, neueste_zuerst=False, mit_volltext=False, nur_krypto=False) -> list[dict]:
        bed, par = self._filter(seit, None, coin, quelle, stimmung, nur_krypto=nur_krypto)
        sql = (f"SELECT {SPALTEN}{', a.volltext' if mit_volltext else ''}, "
               "COALESCE(NULLIF(snippet(artikel_fts, 2, '[[', ']]', ' … ', 16), ''), "
               "snippet(artikel_fts, 1, '[[', ']]', ' … ', 16)) AS ausschnitt, "
               "bm25(artikel_fts, 10.0, 4.0, 1.0) AS rang "
               "FROM artikel_fts JOIN artikel a ON a.id = artikel_fts.rowid WHERE artikel_fts MATCH ?")
        if bed:
            sql += " AND " + " AND ".join(bed)
        sql += " ORDER BY " + ("a.datum DESC" if neueste_zuerst else "rang") + " LIMIT ?"
        ausdruck = fts_ausdruck(woerter)
        try:
            zeilen = self.con.execute(sql, [ausdruck, *par, limit]).fetchall()
        except sqlite3.OperationalError:   # ungültige Profi-Syntax -> als normale Wörter suchen
            ausdruck = " ".join('"' + w.replace('"', "") + '"' for w in " ".join(woerter).split())
            zeilen = self.con.execute(sql, [ausdruck, *par, limit]).fetchall()
        return [dict(r) for r in zeilen]

    def hole(self, artikel_id: int) -> dict | None:
        row = self.con.execute("SELECT * FROM artikel WHERE id=?", (artikel_id,)).fetchone()
        return dict(row) if row else None

    def coin_statistik(self, von: str, bis: str) -> dict[str, dict]:
        zeilen = self.con.execute(
            """SELECT c.coin, COUNT(*) AS artikel, SUM(c.im_titel) AS im_titel, AVG(a.stimmung) AS stimmung
               FROM artikel_coins c JOIN artikel a ON a.id = c.artikel_id
               WHERE a.datum >= ? AND a.datum < ? AND (c.im_titel = 1 OR c.anzahl >= 2)
               GROUP BY c.coin""", (von, bis)).fetchall()
        return {r["coin"]: dict(r) for r in zeilen}

    def archiv_start(self) -> str | None:
        """Seit wann sammelt der Scraper? (für faire Vergleiche mit früheren Zeiträumen)"""
        return self.con.execute("SELECT MIN(gefunden_am) FROM artikel").fetchone()[0]

    def statistik(self) -> dict:
        gesamt = self.con.execute(
            """SELECT COUNT(*) AS artikel, COUNT(DISTINCT quelle) AS quellen,
                      MIN(datum) AS aelteste, MAX(datum) AS neueste,
                      SUM(volltext_status = 'seite') AS seite, SUM(volltext_status = 'feed') AS feed,
                      SUM(volltext_status = 'ausstehend') AS ausstehend, SUM(volltext_status = 'ohne') AS ohne
               FROM artikel""").fetchone()
        pro_quelle = self.con.execute(
            """SELECT quelle, COUNT(*) AS artikel, SUM(datum >= ?) AS letzte_24h,
                      SUM(volltext_status IN ('seite', 'feed')) AS mit_volltext, MAX(datum) AS neueste
               FROM artikel GROUP BY quelle ORDER BY artikel DESC""", (seit_iso(24),)).fetchall()
        return {"gesamt": dict(gesamt), "pro_quelle": [dict(r) for r in pro_quelle]}

    # ---------- Zustand von Client & Quellen ----------

    def lade_client_zustand(self) -> tuple[dict[str, float], dict[str, tuple]]:
        pausen = {r["domain"]: r["bis"] for r in self.con.execute("SELECT domain, bis FROM domain_pausen")}
        cache = {r["url"]: (r["etag"], r["last_modified"])
                 for r in self.con.execute("SELECT url, etag, last_modified FROM http_cache")}
        return pausen, cache

    def speichere_client_zustand(self, client) -> None:
        import time
        with self.con:
            self.con.execute("DELETE FROM domain_pausen")
            self.con.executemany("INSERT INTO domain_pausen VALUES (?, ?)",
                                 [(d, bis) for d, bis in client.pausen.items() if bis > time.time()])
            self.con.executemany("INSERT OR REPLACE INTO http_cache VALUES (?, ?, ?)",
                                 [(url, e, lm) for url, (e, lm) in client.http_cache.items()])

    def speichere_quellen_status(self, eintraege: list[tuple[str, str, int, int]]) -> None:
        jetzt = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        with self.con:
            self.con.executemany("INSERT OR REPLACE INTO quellen_status VALUES (?, ?, ?, ?, ?)",
                                 [(name, jetzt, status, gef, neu) for name, status, gef, neu in eintraege])

    def quellen_status(self) -> dict[str, dict]:
        return {r["name"]: dict(r) for r in self.con.execute("SELECT * FROM quellen_status")}

    def pausen(self) -> list[dict]:
        import time
        return [dict(r) for r in self.con.execute(
            "SELECT domain, bis FROM domain_pausen WHERE bis > ? ORDER BY bis", (time.time(),))]
