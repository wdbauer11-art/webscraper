"""Krypto-News-Scraper: sammelt, analysiert und durchsucht Krypto-Nachrichten."""

import logging
import warnings

# trafilatura importiert optionale urllib3-Teile und meldet dann eine harmlose Warnung
warnings.filterwarnings("ignore", message="SOCKS support")
for _name in ("trafilatura", "htmldate", "courlan", "charset_normalizer"):
    logging.getLogger(_name).setLevel(logging.CRITICAL)
