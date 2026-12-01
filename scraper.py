"""
Einfacher, höflicher Webscraper.

Standardziel: https://books.toscrape.com (eine Übungsseite, die zum Scrapen gedacht ist).
Holt Titel, Preis, Bewertung, Verfügbarkeit und Link aller Bücher,
folgt der Paginierung und speichert alles als CSV und JSON.

Aufruf:
    py scraper.py                    # alle Seiten
    py scraper.py --max-seiten 3     # nur die ersten 3 Seiten
    py scraper.py --pause 2.0        # 2 Sekunden Pause zwischen Anfragen
"""

import argparse
import csv
import json
import time
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

START_URL = "https://books.toscrape.com/catalogue/page-1.html"
USER_AGENT = "LernScraper/1.0 (+Lernprojekt)"

BEWERTUNG = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}


# ---------- 1. Anfrage senden ----------

def erstelle_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    return session


def darf_scrapen(url: str) -> bool:
    """Prüft die robots.txt der Seite."""
    teile = urlparse(url)
    robots = RobotFileParser(f"{teile.scheme}://{teile.netloc}/robots.txt")
    try:
        robots.read()
    except Exception:
        return True  # keine robots.txt erreichbar -> keine Einschränkungen bekannt
    return robots.can_fetch(USER_AGENT, url)


def lade_seite(session: requests.Session, url: str, versuche: int = 3) -> str | None:
    """Lädt eine Seite mit einfachen Wiederholungen bei Fehlern."""
    for versuch in range(1, versuche + 1):
        try:
            antwort = session.get(url, timeout=15)
            if antwort.status_code == 404:
                return None
            antwort.raise_for_status()
            antwort.encoding = "utf-8"
            return antwort.text
        except requests.RequestException as fehler:
            print(f"  ! Fehler bei {url} (Versuch {versuch}/{versuche}): {fehler}")
            time.sleep(2 * versuch)
    return None


# ---------- 2.+3. HTML parsen und Daten extrahieren ----------

def parse_buecher(html: str, seiten_url: str) -> tuple[list[dict], str | None]:
    """Gibt (Liste der Bücher, URL der nächsten Seite oder None) zurück."""
    soup = BeautifulSoup(html, "html.parser")
    buecher = []

    for artikel in soup.select("article.product_pod"):
        link = artikel.select_one("h3 a")
        preis_text = artikel.select_one(".price_color").get_text(strip=True)
        sterne_klasse = artikel.select_one("p.star-rating")["class"]
        sterne = next((BEWERTUNG[k] for k in sterne_klasse if k in BEWERTUNG), None)

        buecher.append({
            "titel": link["title"],
            "preis_gbp": float(preis_text.replace("£", "").replace("Â", "")),
            "bewertung": sterne,
            "verfuegbar": artikel.select_one(".availability").get_text(strip=True),
            "url": urljoin(seiten_url, link["href"]),
        })

    weiter = soup.select_one("li.next a")
    naechste = urljoin(seiten_url, weiter["href"]) if weiter else None
    return buecher, naechste


# ---------- 4. Speichern ----------

def speichern(daten: list[dict], basisname: str = "ergebnisse") -> None:
    if not daten:
        print("Keine Daten zum Speichern.")
        return

    with open(f"{basisname}.csv", "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=daten[0].keys(), delimiter=";")
        writer.writeheader()
        writer.writerows(daten)

    with open(f"{basisname}.json", "w", encoding="utf-8") as f:
        json.dump(daten, f, ensure_ascii=False, indent=2)

    print(f"Gespeichert: {basisname}.csv und {basisname}.json ({len(daten)} Einträge)")


# ---------- Hauptprogramm ----------

def main() -> None:
    parser = argparse.ArgumentParser(description="Einfacher Webscraper")
    parser.add_argument("--start", default=START_URL, help="Start-URL")
    parser.add_argument("--max-seiten", type=int, default=0, help="0 = alle Seiten")
    parser.add_argument("--pause", type=float, default=1.0, help="Sekunden zwischen Anfragen")
    parser.add_argument("--ausgabe", default="ergebnisse", help="Dateiname ohne Endung")
    args = parser.parse_args()

    if not darf_scrapen(args.start):
        print("robots.txt verbietet das Scrapen dieser URL. Abbruch.")
        return

    session = erstelle_session()
    alle = []
    url = args.start
    seite = 0

    while url:
        seite += 1
        print(f"Seite {seite}: {url}")
        html = lade_seite(session, url)
        if html is None:
            break

        buecher, url = parse_buecher(html, url)
        alle.extend(buecher)
        print(f"  -> {len(buecher)} Bücher gefunden (gesamt: {len(alle)})")

        if args.max_seiten and seite >= args.max_seiten:
            break
        if url:
            time.sleep(args.pause)  # Server schonen

    speichern(alle, args.ausgabe)


if __name__ == "__main__":
    main()
