"""
Einstellungen und Quellen des Krypto-News-Scrapers.

Hier kannst du Quellen hinzufügen/entfernen und die Analyse anpassen.
"""

from dataclasses import dataclass
from pathlib import Path

VERSION = "2.0"
ROBOTS_NAME = "CryptoNewsScraper"
USER_AGENT = f"Mozilla/5.0 (compatible; {ROBOTS_NAME}/{VERSION}; lokales Lernprojekt)"

PROJEKT = Path(__file__).resolve().parent.parent
DATEN = PROJEKT / "daten"
DB_DATEI = DATEN / "cryptonews.db"
COIN_CACHE = DATEN / "coins.json"
ALARM_LOG = DATEN / "alarme.log"

# --- Höflichkeit & Robustheit ---
PAUSE_PRO_DOMAIN = 1.5        # Sekunden zwischen zwei Anfragen an dieselbe Website
TIMEOUT = 20                  # Sekunden pro Anfrage
PAUSE_BEI_429 = 20 * 60       # so lange wird eine Website pausiert, wenn sie "zu viele Anfragen" meldet
MAX_PAUSE = 6 * 3600
MAX_VOLLTEXT_VERSUCHE = 3     # danach gibt der Scraper bei einem Artikel auf
MIN_FEED_VOLLTEXT = 1500      # liefert der Feed so viel Text, wird die Artikelseite nicht geladen

# --- Analyse ---
ANZAHL_COINS = 150            # Top-N Coins nach Marktkapitalisierung (CoinGecko) für die Erkennung
STIMMUNG_SCHWELLE = 0.2       # ab +0.2 bullish, ab -0.2 bearish


@dataclass(frozen=True)
class Quelle:
    name: str
    feed: str                      # RSS/Atom-Feed
    sprache: str = "en"
    sitemap: str | None = None     # Google-News-Sitemap (alle Artikel der letzten ~48 h)
    suche: str | None = None       # Such-Feed, Platzhalter {q}
    tag: str | None = None         # Themen-Feed, Platzhalter {slug}
    blaettern: bool = False        # Feed unterstützt ?paged=2,3,... (ältere Artikel)
    seiten_laden: bool = True      # Artikelseiten für den Volltext abrufen? (False, wenn die Seite Bots blockt)


QUELLEN: list[Quelle] = [
    Quelle("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/",
           sitemap="https://www.coindesk.com/arc/outboundfeeds/news-sitemap-index"),
    Quelle("Cointelegraph", "https://cointelegraph.com/rss",
           tag="https://cointelegraph.com/rss/tag/{slug}"),
    Quelle("Decrypt", "https://decrypt.co/feed",
           sitemap="https://decrypt.co/news-sitemap.xml"),
    Quelle("The Block", "https://www.theblock.co/rss.xml",
           sitemap="https://www.theblock.co/sitemap_tbco_news.xml", blaettern=True),
    Quelle("Bitcoin Magazine", "https://bitcoinmagazine.com/.rss/full/", blaettern=True),
    Quelle("CryptoSlate", "https://cryptoslate.com/feed/",
           sitemap="https://cryptoslate.com/news-sitemap.xml",
           tag="https://cryptoslate.com/tag/{slug}/feed/", blaettern=True),
    Quelle("CryptoPotato", "https://cryptopotato.com/feed/",
           tag="https://cryptopotato.com/tag/{slug}/feed/", blaettern=True),
    Quelle("crypto.news", "https://crypto.news/feed/",
           sitemap="https://crypto.news/news-sitemap.xml",
           tag="https://crypto.news/tag/{slug}/feed/", blaettern=True),
    Quelle("U.Today", "https://u.today/rss", sitemap="https://u.today/googlenews"),
    Quelle("NewsBTC", "https://www.newsbtc.com/feed/",
           sitemap="https://www.newsbtc.com/news-sitemap.xml",
           suche="https://www.newsbtc.com/?s={q}&feed=rss2",
           tag="https://www.newsbtc.com/tag/{slug}/feed/", blaettern=True),
    Quelle("Bitcoinist", "https://bitcoinist.com/feed/",
           suche="https://bitcoinist.com/?s={q}&feed=rss2",
           tag="https://bitcoinist.com/tag/{slug}/feed/", blaettern=True),
    Quelle("Bitcoin.com", "https://news.bitcoin.com/feed/",
           sitemap="https://news.bitcoin.com/news-sitemap.xml",
           tag="https://news.bitcoin.com/tag/{slug}/feed/", blaettern=True),
    Quelle("Cryptonews", "https://cryptonews.com/news/feed/",
           suche="https://cryptonews.com/?s={q}&feed=rss2", blaettern=True),
    Quelle("CoinJournal", "https://coinjournal.net/feed/", blaettern=True),
    Quelle("DL News", "https://www.dlnews.com/arc/outboundfeeds/rss/"),
    Quelle("BeInCrypto", "https://beincrypto.com/feed/",
           sitemap="https://beincrypto.com/sitemaps/sitemap_news.xml",
           blaettern=True, seiten_laden=False),
    Quelle("The Defiant", "https://thedefiant.io/api/feed", seiten_laden=False),
    # deutschsprachig
    Quelle("BTC-ECHO", "https://www.btc-echo.de/feed/", sprache="de",
           suche="https://www.btc-echo.de/?s={q}&feed=rss2", blaettern=True),
    Quelle("BeInCrypto DE", "https://de.beincrypto.com/feed/", sprache="de", seiten_laden=False),
]


# --- Coin-Erkennung ---

# Wird genutzt, falls CoinGecko nicht erreichbar ist.
STANDARD_COINS = [
    ("BTC", "Bitcoin"), ("ETH", "Ethereum"), ("USDT", "Tether"), ("XRP", "XRP"), ("BNB", "BNB"),
    ("SOL", "Solana"), ("USDC", "USDC"), ("DOGE", "Dogecoin"), ("TRX", "TRON"), ("ADA", "Cardano"),
    ("HYPE", "Hyperliquid"), ("LINK", "Chainlink"), ("XLM", "Stellar"), ("SUI", "Sui"),
    ("BCH", "Bitcoin Cash"), ("AVAX", "Avalanche"), ("HBAR", "Hedera"), ("LTC", "Litecoin"),
    ("TON", "Toncoin"), ("SHIB", "Shiba Inu"), ("DOT", "Polkadot"), ("XMR", "Monero"),
    ("UNI", "Uniswap"), ("AAVE", "Aave"), ("PEPE", "Pepe"), ("NEAR", "NEAR Protocol"),
    ("APT", "Aptos"), ("ONDO", "Ondo"), ("ENA", "Ethena"), ("TAO", "Bittensor"),
    ("ETC", "Ethereum Classic"), ("ARB", "Arbitrum"), ("WLD", "Worldcoin"), ("ATOM", "Cosmos Hub"),
    ("FIL", "Filecoin"), ("KAS", "Kaspa"), ("ICP", "Internet Computer"), ("TRUMP", "Official Trump"),
    ("WLFI", "World Liberty Financial"),
]

# Zusätzliche Schreibweisen
COIN_ALIASE = {
    "BTC": ["Bitcoin"], "ETH": ["Ethereum", "Ether"], "XRP": ["Ripple"], "BNB": ["Binance Coin"],
    "DOGE": ["Dogecoin"], "SOL": ["Solana"], "ADA": ["Cardano"], "TRX": ["Tron"], "TON": ["Toncoin"],
    "LINK": ["Chainlink"], "DOT": ["Polkadot"], "LTC": ["Litecoin"], "SHIB": ["Shiba Inu"],
    "XMR": ["Monero"], "USDT": ["Tether"], "HYPE": ["Hyperliquid"],
}

# Coin-Namen, die auch normale Wörter sind -> werden nur über ihr Kürzel ($SYM / SYM) erkannt
MEHRDEUTIGE_NAMEN = {
    "stellar", "avalanche", "cosmos", "maker", "dash", "render", "jupiter", "mantle", "stacks",
    "immutable", "gala", "flow", "beam", "core", "sonic", "story", "pump", "plasma", "sky", "usual",
    "gate", "world", "pi", "safe", "gas", "optimism", "movement", "virtual", "harmony", "oasis",
    "spark", "theta", "helium", "zora", "trump", "aerodrome", "monad", "sei", "ether.fi",
    "just", "rain", "kite", "grass", "pearl", "midnight", "derive", "quant", "lighter", "olympus",
    "aero", "flare", "kucoin", "stable", "bitway", "unibase", "quantum",
}

# Kürzel, die zu oft normale Abkürzungen/Wörter sind (2-stellige werden ohnehin ignoriert)
MEHRDEUTIGE_SYMBOLE = {
    "ONE", "GAS", "MOVE", "USD", "ETF", "SEC", "CEO", "NFT", "DAO", "TVL", "API", "THE", "NEW", "TOP",
    "BIG", "FUN", "SAFE", "REAL", "HOME", "SUPER", "TRUMP", "FED", "IMF", "CFTC", "FBI", "DOJ", "IRS",
    "GDP", "CPI", "ATH", "USA", "NOW", "ANY", "KEY", "HOT", "OUT", "WIN", "DEFI", "CORE", "MAX",
    "PUMP", "STORY", "BIT", "JUST", "ACT", "DOG", "CAT", "NOT", "SUN", "EUR", "GBP", "JPY", "CNY",
    "CHF", "PEOPLE", "MAGA", "SAND", "APE", "ZK", "MEME", "BANK", "GOLD", "PAX", "FLOW", "BEAM",
    "GALA", "RAY", "DASH", "MANTA", "ALT", "AIR", "WAL", "RED", "TRAC", "OMNI", "VET", "SPX", "LAYER",
    "BTW", "FYI", "IMO", "LOL", "OMG", "WTF", "CEX", "DEX", "OTC", "KYC", "AML", "RWA", "IPO", "LLM",
}

# Woran ein Artikel ohne erkannten Coin trotzdem als Krypto-Thema erkannt wird
KRYPTO_BEGRIFFE = [
    "crypto", "cryptocurrency", "cryptocurrencies", "krypto", "kryptowährung", "kryptowährungen",
    "blockchain", "blockchains", "token", "tokens", "tokenized", "tokenization", "tokenisierung",
    "stablecoin", "stablecoins", "defi", "nft", "nfts", "web3", "on-chain", "onchain", "wallet",
    "wallets", "mining", "miner", "miners", "dao", "dex", "airdrop", "staking", "validator",
    "validators", "layer 2", "layer-2", "smart contract", "smart contracts", "memecoin", "memecoins",
    "altcoin", "altcoins", "satoshi", "halving", "digital asset", "digital assets", "digitale assets",
    "virtual asset", "virtual assets", "cbdc", "coinbase", "binance", "kraken", "bybit", "okx",
    "metamask", "protocol", "bridge", "rollup", "dat", "dats", "digital asset treasury",
    "lending pool", "liquidity pool", "polymarket", "prediction market", "prediction markets",
    "tokenholder", "tokenholders", "custody", "self-custody", "spot etf",
]

# --- Stimmung (sehr einfache Wortlisten-Analyse, EN + DE) ---
BULLISH = [
    "surge", "surges", "surged", "surging", "soar", "soars", "soared", "soaring", "rally", "rallies",
    "rallied", "rallying", "jump", "jumps", "jumped", "gain", "gains", "gained", "rise", "rises",
    "rising", "rose", "climb", "climbs", "climbed", "record high", "all-time high", "new high", "ath",
    "bullish", "bull run", "breakout", "breaks out", "rebound", "rebounds", "rebounded", "recover",
    "recovers", "recovered", "recovery", "approve", "approves", "approved", "approval", "adoption",
    "adopts", "inflow", "inflows", "partnership", "partners with", "upgrade", "upgraded",
    "accumulate", "accumulates", "accumulation", "buys", "bought", "boost", "boosts", "boosted",
    "milestone", "outperform", "outperforms", "optimism", "optimistic", "uptrend", "skyrocket",
    "skyrockets", "green light", "beats", "strong demand", "institutional demand", "pump", "pumps",
    # deutsch
    "steigt", "steigen", "gestiegen", "anstieg", "kursanstieg", "rallye", "rekord", "rekordhoch",
    "allzeithoch", "bullisch", "erholung", "erholt", "zulassung", "genehmigt", "genehmigung", "kauft",
    "gekauft", "zuflüsse", "zufluss", "gewinne", "gewinnt", "durchbruch", "optimismus", "optimistisch",
    "aufwärtstrend", "legt zu", "springt", "höhenflug", "kaufsignal",
]
BEARISH = [
    "crash", "crashes", "crashed", "plunge", "plunges", "plunged", "tumble", "tumbles", "tumbled",
    "slump", "slumps", "slumped", "drop", "drops", "dropped", "fall", "falls", "fell", "falling",
    "decline", "declines", "declined", "sell-off", "selloff", "sells off", "bearish", "bear market",
    "liquidation", "liquidations", "liquidated", "hack", "hacked", "hacker", "hackers", "exploit",
    "exploited", "scam", "scams", "fraud", "lawsuit", "sues", "sued", "ban", "bans", "banned",
    "outflow", "outflows", "loss", "losses", "fear", "fears", "warning", "warns", "warned",
    "collapse", "collapses", "collapsed", "bankrupt", "bankruptcy", "insolvency", "investigation",
    "probe", "charged", "arrested", "arrest", "dump", "dumps", "dumped", "rug pull", "stolen",
    "drain", "drained", "vulnerability", "struggle", "struggles", "struggling", "worst", "downtrend",
    "slide", "slides", "slid", "sinks", "sank", "weak", "weakness", "rejects", "rejected",
    "crackdown", "breach",
    # deutsch
    "fällt", "gefallen", "absturz", "stürzt", "einbruch", "bricht ein", "verlust", "verluste",
    "bärisch", "gehackt", "hackerangriff", "betrug", "klage", "verklagt", "verbot", "verboten",
    "abflüsse", "abfluss", "warnung", "warnt", "pleite", "insolvenz", "ermittlungen", "minus",
    "schwach", "schwäche", "sinkt", "gesunken", "kursrutsch", "ausverkauf", "angst", "verkaufsdruck",
    "abwärtstrend",
]
