"""
HTTP-Client des Scrapers:
- höflich:  Pause pro Website, beachtet robots.txt (inkl. Crawl-delay), ehrlicher User-Agent
- robust:   automatische Wiederholung bei Netzwerk-/Serverfehlern
- sparsam:  ETag/Last-Modified-Cache (304 = "nichts Neues"), pausiert Websites nach 429
"""

from __future__ import annotations

import threading
import time
from collections import Counter
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import config


def domain_von(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host.removeprefix("www.")


@dataclass
class Antwort:
    url: str
    status: int = 0
    inhalt: bytes = b""
    grund: str = ""          # warum es nicht geklappt hat (pausiert, robots, http_404, ...)

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    @property
    def unveraendert(self) -> bool:
        return self.status == 304


class Client:
    def __init__(self, pause: float = config.PAUSE_PRO_DOMAIN,
                 pausen: dict[str, float] | None = None,
                 http_cache: dict[str, tuple[str | None, str | None]] | None = None):
        self.pause = pause
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": config.USER_AGENT,
            "Accept-Language": "en,de;q=0.8",
        })
        wiederholen = Retry(
            total=2, connect=2, read=2, backoff_factor=1.0,
            status_forcelist=(500, 502, 504), allowed_methods=frozenset({"GET"}),
            respect_retry_after_header=False, raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=wiederholen, pool_connections=32, pool_maxsize=32)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

        self.pausen: dict[str, float] = dict(pausen or {})   # domain -> Unix-Zeit, bis wann pausiert
        self.http_cache = dict(http_cache or {})              # url -> (etag, last_modified)
        self.statistik: Counter = Counter()
        self.gesperrt: set[str] = set()                       # Domains, die uns in diesem Lauf blocken
        self._403: Counter = Counter()
        self._letzter: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._lock = threading.Lock()

    # ---------- Hilfen ----------

    def _lock_fuer(self, schluessel: str) -> threading.Lock:
        with self._lock:
            if schluessel not in self._locks:
                self._locks[schluessel] = threading.Lock()
            return self._locks[schluessel]

    def ist_pausiert(self, domain: str) -> bool:
        return self.pausen.get(domain, 0) > time.time()

    def pausiere(self, domain: str, retry_after: str | None = None) -> None:
        sekunden: float = config.PAUSE_BEI_429
        if retry_after:
            try:
                sekunden = int(retry_after)
            except ValueError:
                try:
                    sekunden = parsedate_to_datetime(retry_after).timestamp() - time.time()
                except (TypeError, ValueError):
                    pass
        sekunden = max(60, min(sekunden, config.MAX_PAUSE))
        with self._lock:
            self.pausen[domain] = time.time() + sekunden

    def _robots_fuer(self, url: str) -> RobotFileParser:
        teile = urlsplit(url)
        basis = f"{teile.scheme}://{teile.netloc}"
        if basis in self._robots:
            return self._robots[basis]
        with self._lock_fuer("robots:" + basis):
            if basis in self._robots:
                return self._robots[basis]
            parser = RobotFileParser()
            try:
                r = self.session.get(basis + "/robots.txt", timeout=10)
                if r.status_code == 200:
                    parser.parse(r.text.splitlines())
                elif 400 <= r.status_code < 500:
                    parser.allow_all = True          # keine robots.txt -> keine Einschränkungen
                else:
                    parser.disallow_all = True       # Server-Fehler -> sicherheitshalber nichts laden
            except requests.RequestException:
                parser.disallow_all = True
            self._robots[basis] = parser
            return parser

    # ---------- Abruf ----------

    def get(self, url: str, *, bedingt: bool = False) -> Antwort:
        """Lädt eine URL. bedingt=True nutzt den ETag-Cache (Antwort 304 = unverändert)."""
        domain = domain_von(url)
        if self.ist_pausiert(domain):
            self.statistik["pausiert"] += 1
            return Antwort(url, grund="pausiert")
        if domain in self.gesperrt:
            self.statistik["gesperrt"] += 1
            return Antwort(url, grund="gesperrt")

        robots = self._robots_fuer(url)
        if not robots.can_fetch(config.ROBOTS_NAME, url):
            self.statistik["robots.txt"] += 1
            return Antwort(url, grund="robots")
        crawl_delay = robots.crawl_delay(config.ROBOTS_NAME) or 0
        pause = min(max(self.pause, float(crawl_delay)), 30.0)

        kopf = {}
        if bedingt and url in self.http_cache:
            etag, geaendert = self.http_cache[url]
            if etag:
                kopf["If-None-Match"] = etag
            if geaendert:
                kopf["If-Modified-Since"] = geaendert

        with self._lock_fuer(domain):
            if self.ist_pausiert(domain):
                return Antwort(url, grund="pausiert")
            warten = self._letzter.get(domain, 0.0) + pause - time.monotonic()
            if warten > 0:
                time.sleep(warten)
            try:
                r = self.session.get(url, headers=kopf, timeout=config.TIMEOUT)
            except requests.RequestException:
                self.statistik["netzwerkfehler"] += 1
                return Antwort(url, grund="netzwerk")
            finally:
                self._letzter[domain] = time.monotonic()

        self.statistik["anfragen"] += 1
        if r.status_code == 304:
            self.statistik["unverändert (304)"] += 1
            return Antwort(r.url, 304)
        if r.ok:
            if bedingt:
                self.http_cache[url] = (r.headers.get("ETag"), r.headers.get("Last-Modified"))
            self._403[domain] = 0
            return Antwort(r.url, r.status_code, r.content)

        if r.status_code == 429 or (r.status_code == 503 and r.headers.get("Retry-After")):
            self.pausiere(domain, r.headers.get("Retry-After"))
        elif r.status_code in (401, 403):
            self._403[domain] += 1
            if self._403[domain] >= 2:   # zweimal hintereinander geblockt -> Website in Ruhe lassen
                self.gesperrt.add(domain)
        self.statistik[f"HTTP {r.status_code}"] += 1
        return Antwort(r.url, r.status_code, grund=f"http_{r.status_code}")
