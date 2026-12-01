"""
Krypto-News-Scraper – Startpunkt.

    py crypto_news.py --help        alle Befehle anzeigen
    py crypto_news.py               News sammeln

Der eigentliche Code liegt im Ordner cryptonews/.
"""

from cryptonews.cli import main

if __name__ == "__main__":
    main()
