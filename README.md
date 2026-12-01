# Webscraper

Zwei Python-Scraper:

- **`crypto_news.py`**: Krypto-News-Scraper. Sammelt Artikel aus rund 20 Krypto-News-Quellen (RSS-Feeds und News-Sitemaps), lädt die Volltexte, erkennt Coins und Marktstimmung und speichert alles in einem durchsuchbaren SQLite-Archiv.
- **`scraper.py`**: einfacher Übungs-Scraper für [books.toscrape.com](https://books.toscrape.com). Holt Titel, Preis, Bewertung und Verfügbarkeit und speichert sie als CSV und JSON.

## Einrichtung

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Krypto-News-Scraper

```powershell
.\.venv\Scripts\python.exe crypto_news.py                          # News sammeln (wie 'sammeln')
.\.venv\Scripts\python.exe crypto_news.py sammeln --tief           # zusätzlich ältere Feed-Seiten durchgehen
.\.venv\Scripts\python.exe crypto_news.py liste --coin SOL         # neueste Solana-News
.\.venv\Scripts\python.exe crypto_news.py suchen etf zulassung     # Volltextsuche im Archiv
.\.venv\Scripts\python.exe crypto_news.py tiefensuche "solana"     # alle Quellen gezielt nach einem Thema durchsuchen
.\.venv\Scripts\python.exe crypto_news.py lesen 123                # Artikel 123 komplett lesen
.\.venv\Scripts\python.exe crypto_news.py trends                   # Coin-Trends, Marktstimmung, Top-Storys
.\.venv\Scripts\python.exe crypto_news.py beobachten --alarm hack  # alle 15 Min. prüfen, Alarm bei "hack"
.\.venv\Scripts\python.exe crypto_news.py bericht --oeffnen        # HTML-Bericht erstellen und öffnen
.\.venv\Scripts\python.exe crypto_news.py export --format json     # Archiv exportieren
.\.venv\Scripts\python.exe crypto_news.py status                   # Archiv- und Quellenstatus
```

Alle Daten (Archiv, Bericht, Exporte, Alarm-Log) landen im Ordner `daten/`. Er wird beim ersten Lauf angelegt und nicht ins Repository übernommen.

Der Code liegt im Paket `cryptonews/`:

| Datei | Aufgabe |
|---|---|
| `config.py` | Quellen, Pfade, Wortlisten |
| `netz.py` | HTTP-Abrufe, Pausen pro Website, `robots.txt`, Wiederholungen |
| `quellen.py` | Feeds und Sitemaps einlesen |
| `volltext.py` | Artikeltext extrahieren |
| `analyse.py` | Coin-Erkennung, Stimmung, Gruppierung gleicher Storys |
| `datenbank.py` | SQLite-Archiv mit Volltextsuche |
| `sammler.py` | Sammel-Ablauf |
| `bericht.py` | HTML-Bericht |
| `cli.py` | Kommandozeile |

## Bücher-Scraper

```powershell
.\.venv\Scripts\python.exe scraper.py                  # alle Seiten
.\.venv\Scripts\python.exe scraper.py --max-seiten 3   # nur die ersten 3 Seiten
.\.venv\Scripts\python.exe scraper.py --pause 2        # 2 Sekunden Pause zwischen den Seiten
```

## Fairness

Beide Scraper melden sich mit einem eigenen User-Agent, halten die `robots.txt` ein und warten zwischen Anfragen an dieselbe Website. Wenn eine Website „zu viele Anfragen“ meldet, pausiert der News-Scraper sie eine Weile.
