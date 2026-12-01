"""Quellen lesen: RSS/Atom-Feeds, Google-News-Sitemaps, Such- und Tag-Feeds."""

from __future__ import annotations

import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from calendar import timegm
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit

import feedparser
from bs4 import BeautifulSoup

from .config import Quelle
from .netz import Antwort, Client

TRACKING = {"ref", "source", "fbclid", "gclid", "mc_cid", "mc_eid", "cmpid", "rss", "feed"}
BLOCK_TAGS = ["p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "tr", "pre", "section"]
BOILERPLATE = re.compile(
    r"^(the post .+ appeared first on .+|read more\b.*|continue reading\b.*|weiterlesen\b.*"
    r"|der beitrag .+ erschien zuerst auf .+)$", re.I)


@dataclass
class Kandidat:
    link: str
    quelle: str
    sprache: str
    titel: str = ""
    datum: str | None = None       # ISO, UTC
    zusammenfassung: str = ""
    feed_text: str = ""            # (Voll-)Text, den der Feed selbst mitliefert
    autor: str = ""
    tags: list[str] = field(default_factory=list)
    herkunft: str = "feed"         # feed | sitemap | suche | tag
    seiten_laden: bool = True


@dataclass
class QuellenErgebnis:
    name: str
    status: str
    kandidaten: list[Kandidat] = field(default_factory=list)


# ---------- Hilfsfunktionen ----------

def normalisiere_link(url: str) -> str:
    """Entfernt Tracking-Parameter, Anker und Schrägstrich am Ende -> gleiche Artikel = gleicher Link."""
    teile = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(teile.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in TRACKING]
    pfad = teile.path.rstrip("/") or "/"
    return urlunsplit((teile.scheme.lower(), teile.netloc.lower(), pfad, urlencode(query), ""))


def zu_iso(wert) -> str | None:
    """Wandelt Datumsangaben aus Feeds/Sitemaps in ISO-Zeit (UTC) um."""
    if not wert:
        return None
    try:
        if isinstance(wert, time.struct_time):
            dt = datetime.fromtimestamp(timegm(wert), tz=timezone.utc)
        elif isinstance(wert, datetime):
            dt = wert
        else:
            s = str(wert).strip()
            try:
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            except ValueError:
                dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt = dt.astimezone(timezone.utc).replace(microsecond=0)
        jetzt = datetime.now(timezone.utc).replace(microsecond=0)
        if dt > jetzt + timedelta(hours=2):     # Datum in der Zukunft -> unplausibel
            dt = jetzt
        return dt.isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


def html_zu_text(html: str) -> str:
    if not html:
        return ""
    if "<" not in html:
        text = unescape(html)
    else:
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "figure", "figcaption", "iframe", "noscript", "img"]):
            tag.decompose()
        for br in soup.find_all("br"):
            br.replace_with("\n")
        for tag in soup.find_all(BLOCK_TAGS):
            tag.insert_before("\n")
            tag.insert_after("\n")
        text = soup.get_text()
    zeilen = (re.sub(r"\s+", " ", z).strip() for z in text.splitlines())
    return "\n".join(z for z in zeilen if z and not BOILERPLATE.match(z))


def kuerze(text: str, laenge: int = 400) -> str:
    text = " ".join(text.split())
    if len(text) <= laenge:
        return text
    return text[: laenge - 1].rsplit(" ", 1)[0] + "…"


def slug(text: str) -> str:
    t = text.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def _lokal(tag: str) -> tuple[str, str]:
    """'{namespace}name' -> (namespace, name)"""
    if tag.startswith("{"):
        ns, _, name = tag[1:].partition("}")
        return ns, name
    return "", tag


# ---------- Parser ----------

def lies_feed(antwort: Antwort, quelle: Quelle, herkunft: str = "feed") -> list[Kandidat]:
    feed = feedparser.parse(antwort.inhalt)
    ergebnis = []
    for e in feed.entries:
        link = e.get("link")
        if not link or not link.startswith("http"):
            continue
        inhalt_html = max((c.get("value", "") for c in e.get("content", []) or []), key=len, default="")
        inhalt = html_zu_text(inhalt_html)
        zusammenfassung = html_zu_text(e.get("summary", ""))
        feed_text = max(inhalt, zusammenfassung, key=len)
        ergebnis.append(Kandidat(
            link=normalisiere_link(link),
            quelle=quelle.name,
            sprache=quelle.sprache,
            titel=" ".join(html_zu_text(e.get("title", "")).split()),
            datum=zu_iso(e.get("published_parsed") or e.get("updated_parsed")),
            zusammenfassung=kuerze(zusammenfassung or inhalt),
            feed_text=feed_text,
            autor=e.get("author", "") or "",
            tags=[t.get("term") for t in e.get("tags", []) or [] if t.get("term")],
            herkunft=herkunft,
            seiten_laden=quelle.seiten_laden,
        ))
    return ergebnis


def lies_sitemap(antwort: Antwort, quelle: Quelle) -> list[Kandidat]:
    """Liest eine Google-News-Sitemap (<url><loc>..</loc><news:title>..</news:title>...)."""
    try:
        wurzel = ET.fromstring(antwort.inhalt)
    except ET.ParseError:
        return []
    ergebnis = []
    for url_el in wurzel.iter():
        if _lokal(url_el.tag)[1] != "url":
            continue
        loc = titel = datum = None
        for kind in url_el.iter():
            ns, name = _lokal(kind.tag)
            if name == "loc" and loc is None and "image" not in ns:
                loc = (kind.text or "").strip()
            elif name == "title" and "news" in ns and titel is None:
                titel = (kind.text or "").strip()
            elif name == "publication_date" and datum is None:
                datum = kind.text
        if loc and loc.startswith("http"):
            ergebnis.append(Kandidat(
                link=normalisiere_link(loc), quelle=quelle.name, sprache=quelle.sprache,
                titel=" ".join(unescape(titel or "").split()), datum=zu_iso(datum),
                herkunft="sitemap", seiten_laden=quelle.seiten_laden,
            ))
    return ergebnis


def _status_text(a: Antwort) -> str:
    if a.ok:
        return "ok"
    if a.unveraendert:
        return "unverändert"
    return {
        "pausiert": "pausiert (zu viele Anfragen)",
        "gesperrt": "blockt Bots",
        "robots": "robots.txt verbietet",
        "netzwerk": "Netzwerkfehler",
        "http_429": "429 – pausiert",
        "http_403": "403 – blockt Bots",
    }.get(a.grund, a.grund.replace("http_", "HTTP "))


# ---------- Abruf pro Quelle ----------

def _blaetter_url(feed: str, seite: int) -> str:
    return f"{feed}{'&' if '?' in feed else '?'}paged={seite}"


def hole_quelle(client: Client, quelle: Quelle, seiten: int = 1, sitemaps: bool = True) -> QuellenErgebnis:
    """Feed (+ ältere Feed-Seiten) + News-Sitemap einer Quelle."""
    try:
        kandidaten: list[Kandidat] = []
        a = client.get(quelle.feed, bedingt=True)
        status = _status_text(a)
        if a.ok:
            kandidaten += lies_feed(a, quelle)

        if quelle.blaettern and seiten > 1 and (a.ok or a.unveraendert):
            bekannt = {k.link for k in kandidaten}
            for nr in range(2, seiten + 1):
                b = client.get(_blaetter_url(quelle.feed, nr))
                if not b.ok:
                    break
                neu = [k for k in lies_feed(b, quelle) if k.link not in bekannt]
                if not neu:           # Website liefert dieselbe Seite noch einmal -> Ende
                    break
                kandidaten += neu
                bekannt.update(k.link for k in neu)

        if sitemaps and quelle.sitemap:
            s = client.get(quelle.sitemap, bedingt=True)
            if s.ok:
                kandidaten += lies_sitemap(s, quelle)
            if status != "ok" and s.ok:
                status = f"{status}, Sitemap ok"
        return QuellenErgebnis(quelle.name, status, kandidaten)
    except Exception as fehler:  # eine kaputte Quelle darf den Lauf nicht stoppen
        return QuellenErgebnis(quelle.name, f"Fehler: {type(fehler).__name__}")


def hole_suche(client: Client, quelle: Quelle, begriff: str) -> QuellenErgebnis:
    """Such-Feed und Themen-(Tag-)Feeds einer Quelle für einen Suchbegriff."""
    try:
        kandidaten: list[Kandidat] = []
        status = []
        if quelle.suche:
            a = client.get(quelle.suche.format(q=quote_plus(begriff)))
            status.append(f"Suche {_status_text(a)}")
            if a.ok:
                kandidaten += lies_feed(a, quelle, "suche")
        if quelle.tag:
            slugs = [slug(begriff)]
            woerter = begriff.split()
            if len(woerter) > 1:
                slugs += [slug(w) for w in woerter if len(w) >= 3]
            treffer = 0
            for s in dict.fromkeys(slugs):
                if not s:
                    continue
                a = client.get(quelle.tag.format(slug=s))
                if a.ok:
                    neu = lies_feed(a, quelle, "tag")
                    treffer += len(neu)
                    kandidaten += neu
            status.append(f"Tag {'ok' if treffer else 'kein Treffer'}")
        return QuellenErgebnis(quelle.name, ", ".join(status), kandidaten)
    except Exception as fehler:
        return QuellenErgebnis(quelle.name, f"Fehler: {type(fehler).__name__}")
