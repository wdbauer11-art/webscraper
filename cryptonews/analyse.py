"""Analyse: Coin-Erkennung, Stimmung (bullish/bearish), gleiche Storys gruppieren, Trends."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from statistics import mean

import requests

from . import config

COINGECKO = "https://api.coingecko.com/api/v3/coins/markets"
AUSSCHLUSS = re.compile(r"wrapped|staked|bridged|restaked|binance-peg|liquid staking|\bpeg\b", re.I)


def jetzt_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# ---------- Coins & Kurse (CoinGecko) ----------

def lade_coins(max_alter_minuten: float = 12 * 60) -> tuple[list[dict], str | None]:
    """Top-Coins inkl. Kurs in EUR. Nutzt einen lokalen Cache, um die API zu schonen."""
    cache = None
    try:
        cache = json.loads(config.COIN_CACHE.read_text(encoding="utf-8"))
        alter = datetime.now(timezone.utc) - datetime.fromisoformat(cache["stand"])
        if alter < timedelta(minutes=max_alter_minuten):
            return cache["coins"], cache["stand"]
    except (OSError, ValueError, KeyError, TypeError):
        cache = None

    try:
        r = requests.get(COINGECKO, timeout=15, headers={"User-Agent": config.USER_AGENT}, params={
            "vs_currency": "eur", "order": "market_cap_desc", "per_page": config.ANZAHL_COINS,
            "page": 1, "price_change_percentage": "24h,7d",
        })
        r.raise_for_status()
        coins = [{
            "symbol": c["symbol"].upper(),
            "name": c["name"],
            "id": c["id"],
            "rang": c.get("market_cap_rank"),
            "preis": c.get("current_price"),
            "aenderung_24h": c.get("price_change_percentage_24h"),
            "aenderung_7d": c.get("price_change_percentage_7d_in_currency"),
        } for c in r.json()]
        stand = jetzt_iso()
        config.DATEN.mkdir(parents=True, exist_ok=True)
        config.COIN_CACHE.write_text(json.dumps({"stand": stand, "coins": coins}, ensure_ascii=False),
                                     encoding="utf-8")
        return coins, stand
    except (requests.RequestException, ValueError, KeyError, TypeError, OSError):
        if cache:
            return cache["coins"], cache["stand"]
        return [{"symbol": s, "name": n, "id": n.lower()} for s, n in config.STANDARD_COINS], None


class CoinErkenner:
    """Findet erwähnte Coins über Namen (Groß/klein egal) und Kürzel (nur GROSS bzw. $KÜRZEL)."""

    def __init__(self, coins: list[dict]):
        self.info: dict[str, dict] = {}
        namen: dict[str, str] = {}      # name (klein) -> Symbol
        kuerzel: dict[str, str] = {}    # SYMBOL -> Symbol
        for c in coins:
            sym = c["symbol"].upper()
            name = re.sub(r"[​-‏⁠﻿]", "", c["name"]).strip()   # unsichtbare Zeichen
            if AUSSCHLUSS.search(name) or AUSSCHLUSS.search(c.get("id", "")):
                continue
            if sym in self.info or not re.fullmatch(r"[A-Z0-9]{2,10}", sym):
                continue
            self.info[sym] = c
            for n in [name, *config.COIN_ALIASE.get(sym, [])]:
                if n.lower() not in config.MEHRDEUTIGE_NAMEN and len(n) >= 3:
                    namen.setdefault(n.lower(), sym)
            if len(sym) >= 3 and sym not in config.MEHRDEUTIGE_SYMBOLE:
                kuerzel.setdefault(sym, sym)
        self._namen, self._kuerzel = namen, kuerzel
        self._re_namen = self._muster(namen, re.I)
        self._re_kuerzel = self._muster(kuerzel, 0)
        self._re_dollar = re.compile(r"(?<![\w$])\$([A-Za-z][A-Za-z0-9]{1,9})\b")

    @staticmethod
    def _muster(woerter, flags):
        if not woerter:
            return None
        alternativen = "|".join(map(re.escape, sorted(woerter, key=len, reverse=True)))
        return re.compile(rf"(?<![\w$])(?:{alternativen})(?!\w)", flags)

    def _scan(self, text: str) -> list[str]:
        if not text:
            return []
        treffer = []
        if self._re_namen:
            treffer += [(m.start(), m.end(), self._namen[m.group(0).lower()])
                        for m in self._re_namen.finditer(text)]
        if self._re_kuerzel:
            treffer += [(m.start(), m.end(), self._kuerzel[m.group(0)])
                        for m in self._re_kuerzel.finditer(text)]
        for m in self._re_dollar.finditer(text):
            if m.group(1).upper() in self.info:
                treffer.append((m.start(), m.end(), m.group(1).upper()))
        # Überlappungen auflösen: "Bitcoin Cash" schlägt "Bitcoin"
        treffer.sort(key=lambda t: (t[0], -(t[1] - t[0])))
        ergebnis, ende = [], -1
        for anfang, stop, sym in treffer:
            if anfang >= ende:
                ergebnis.append(sym)
                ende = stop
        return ergebnis

    def finde(self, titel: str, text: str) -> dict[str, dict]:
        """-> {"BTC": {"titel": True, "anzahl": 5}, ...}"""
        ergebnis: dict[str, dict] = {}
        for im_titel, inhalt in ((True, titel), (False, text)):
            for sym in self._scan(inhalt):
                eintrag = ergebnis.setdefault(sym, {"titel": False, "anzahl": 0})
                eintrag["anzahl"] += 1
                eintrag["titel"] = eintrag["titel"] or im_titel
        return ergebnis


# ---------- Stimmung ----------

def _wortmuster(woerter):
    alternativen = "|".join(map(re.escape, sorted(woerter, key=len, reverse=True)))
    return re.compile(rf"(?<!\w)(?:{alternativen})(?!\w)", re.I)


_BULLISH = _wortmuster(config.BULLISH)
_BEARISH = _wortmuster(config.BEARISH)


def stimmung(titel: str, text: str) -> float:
    """-1 (sehr bearish) … +1 (sehr bullish). Titel zählt doppelt."""
    text = text[:4000]
    pos = 2 * len(_BULLISH.findall(titel)) + len(_BULLISH.findall(text))
    neg = 2 * len(_BEARISH.findall(titel)) + len(_BEARISH.findall(text))
    if pos + neg == 0:
        return 0.0
    return round((pos - neg) / (pos + neg + 1), 2)


_KRYPTO = _wortmuster(config.KRYPTO_BEGRIFFE)


def ist_krypto(titel: str, text: str, coins: dict[str, dict]) -> bool:
    """Hat der Artikel wirklich mit Krypto zu tun? (Manche Seiten berichten auch über KI, Tech, ...)"""
    if any(t["titel"] or t["anzahl"] >= 2 for t in coins.values()):
        return True
    return bool(_KRYPTO.search(titel)) or len(_KRYPTO.findall(text[:4000])) >= 2


def stimmung_label(wert: float) -> str:
    if wert >= config.STIMMUNG_SCHWELLE:
        return "bullish"
    if wert <= -config.STIMMUNG_SCHWELLE:
        return "bearish"
    return "neutral"


# ---------- Gleiche Storys gruppieren ----------

STOPPWOERTER = set("""
the a an and or of to in on for with at by from as is are was were be been this that these those it its
into over after amid about than more most new says say said could would will may might can just now how
why what who when where here there their they you your our we his her not no yes vs via up down out off
per top best price prices market markets crypto cryptocurrency cryptocurrencies news today week weekly
daily report update analysis prediction predictions forecast token tokens coin coins first amid
der die das und oder ein eine einen einem einer ist sind war mit von für auf im zu zum zur bei nach aus
über unter wie was wer warum jetzt heute neue neuer neues kurs kurse prognose markt krypto sich nicht
""".split())
TOKEN_ALIAS = {"bitcoin": "btc", "ethereum": "eth", "ether": "eth", "solana": "sol", "ripple": "xrp",
               "dogecoin": "doge", "cardano": "ada"}


def titel_tokens(titel: str) -> set[str]:
    tokens = set()
    for w in re.findall(r"[a-z0-9äöüß]+", titel.lower()):
        w = TOKEN_ALIAS.get(w, w)
        if w in STOPPWOERTER or (len(w) < 3 and not w.isdigit()):
            continue
        if len(w) > 4 and w.endswith("s"):
            w = w[:-1]
        tokens.add(w)
    return tokens


def gruppiere_storys(artikel: list[dict], schwelle: float = 0.4) -> list[dict]:
    """Fasst Artikel verschiedener Quellen über dasselbe Ereignis zusammen (Titel-Ähnlichkeit)."""
    n = len(artikel)
    tokens = [titel_tokens(a["titel"]) for a in artikel]
    zeiten = [datetime.fromisoformat(a["datum"]).timestamp() for a in artikel]
    index = defaultdict(list)
    for i, t in enumerate(tokens):
        for w in t:
            index[w].append(i)

    eltern = list(range(n))

    def wurzel(i):
        while eltern[i] != i:
            eltern[i] = eltern[eltern[i]]
            i = eltern[i]
        return i

    for i in range(n):
        if len(tokens[i]) < 3:
            continue
        kandidaten = set()
        for w in tokens[i]:
            if len(index[w]) <= 80:        # sehr häufige Wörter (z. B. "btc") taugen nicht als Anker
                kandidaten.update(j for j in index[w] if j > i)
        for j in kandidaten:
            if len(tokens[j]) < 3 or abs(zeiten[i] - zeiten[j]) > 48 * 3600:
                continue
            gemeinsam = len(tokens[i] & tokens[j])
            aehnlich = gemeinsam / len(tokens[i] | tokens[j])
            if aehnlich >= schwelle or (gemeinsam >= 4 and aehnlich >= 0.3):
                eltern[wurzel(i)] = wurzel(j)

    gruppen = defaultdict(list)
    for i in range(n):
        gruppen[wurzel(i)].append(artikel[i])

    storys = []
    for mitglieder in gruppen.values():
        mitglieder.sort(key=lambda a: a["datum"])
        quellen = sorted({a["quelle"] for a in mitglieder})
        coins = Counter(c for a in mitglieder for c in a["coins"].split(", ") if c)
        storys.append({
            "titel": mitglieder[0]["titel"],
            "link": mitglieder[0]["link"],
            "artikel": mitglieder,
            "quellen": quellen,
            "anzahl_quellen": len(quellen),
            "erste": mitglieder[0]["datum"],
            "letzte": mitglieder[-1]["datum"],
            "coins": [c for c, _ in coins.most_common(4)],
            "stimmung": round(mean(a["stimmung"] for a in mitglieder), 2),
        })
    storys.sort(key=lambda s: (s["anzahl_quellen"], len(s["artikel"]), s["letzte"]), reverse=True)
    return storys


# ---------- Trends ----------

def trends(db, stunden: float, coins: list[dict], kurs_stand: str | None = None,
           nur_krypto: bool = True) -> dict:
    jetzt = datetime.now(timezone.utc).replace(microsecond=0)
    von = jetzt - timedelta(hours=stunden)
    vorher = von - timedelta(hours=stunden)
    aktuell = db.coin_statistik(von.isoformat(), jetzt.isoformat())
    # Vergleich nur, wenn das Archiv den früheren Zeitraum schon komplett beobachtet hat
    start = db.archiv_start()
    vergleich = bool(start) and start <= vorher.isoformat()
    frueher = db.coin_statistik(vorher.isoformat(), von.isoformat()) if vergleich else {}

    info: dict[str, dict] = {}
    for c in coins:
        info.setdefault(c["symbol"].upper(), c)

    zeilen = []
    for sym, s in aktuell.items():
        c = info.get(sym, {})
        alt = frueher.get(sym, {}).get("artikel", 0)
        zeilen.append({
            "symbol": sym,
            "name": c.get("name", sym),
            "preis": c.get("preis"),
            "aenderung_24h": c.get("aenderung_24h"),
            "aenderung_7d": c.get("aenderung_7d"),
            "artikel": s["artikel"],
            "im_titel": s["im_titel"],
            "vorher": alt if vergleich else None,
            "veraenderung": None if not (vergleich and alt) else round((s["artikel"] - alt) / alt * 100),
            "stimmung": round(s["stimmung"], 2),
        })
    zeilen.sort(key=lambda z: (z["artikel"], z["im_titel"]), reverse=True)

    artikel = db.artikel(seit=von.isoformat(), nur_krypto=nur_krypto)
    labels = Counter(stimmung_label(a["stimmung"]) for a in artikel)
    return {
        "stunden": stunden,
        "von": von.isoformat(),
        "bis": jetzt.isoformat(),
        "kurs_stand": kurs_stand,
        "vergleich_ab": None if vergleich or not start else
        (datetime.fromisoformat(start) + 2 * timedelta(hours=stunden)).isoformat(),
        "markt": {
            "anzahl": len(artikel),
            "stimmung": round(mean(a["stimmung"] for a in artikel), 3) if artikel else 0.0,
            "bullish": labels["bullish"], "bearish": labels["bearish"], "neutral": labels["neutral"],
            "quellen": Counter(a["quelle"] for a in artikel),
        },
        "coins": zeilen,
        "storys": gruppiere_storys(artikel) if artikel else [],
        "artikel": artikel,
    }
