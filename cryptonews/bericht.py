"""Erzeugt einen eigenständigen HTML-Bericht (eine Datei, öffnet in jedem Browser)."""

from __future__ import annotations

from datetime import datetime
from html import escape

from .analyse import stimmung_label


def _zeit(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso).astimezone()
    except (TypeError, ValueError):
        return "–"
    return dt.strftime("%d.%m. %H:%M" if dt.year == datetime.now().year else "%d.%m.%y %H:%M")


def _zahl(wert: float | None, stellen: int | None = None) -> str:
    if wert is None:
        return "–"
    if stellen is None:
        stellen = 2 if abs(wert) >= 1 else (4 if abs(wert) >= 0.01 else 6)
    return f"{wert:,.{stellen}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _link(url: str) -> str:
    return escape(url) if url.startswith(("http://", "https://")) else "#"


def _stimmung(wert: float) -> str:
    label = stimmung_label(wert)
    zeichen = {"bullish": "▲", "bearish": "▼", "neutral": "●"}[label]
    return f'<span class="badge {label}">{zeichen} {wert:+.2f}</span>'


def _prozent(wert: float | None) -> str:
    if wert is None:
        return '<span class="muted">–</span>'
    klasse = "pos" if wert > 0 else "neg" if wert < 0 else "muted"
    return f'<span class="{klasse}">{wert:+.1f} %</span>'.replace(".", ",")


def _vergleich(c: dict) -> str:
    if c["vorher"] is None:
        return '<span class="muted">–</span>'
    return _prozent(c["veraenderung"]) if c["vorher"] else '<span class="muted">neu</span>'


CSS = """
:root{--bg:#f7f7f5;--fg:#1d1d1f;--muted:#6b6b70;--card:#fff;--border:#e3e3e0;--accent:#c2410c;
--pos:#15803d;--neg:#b91c1c;--neu:#6b6b70;--chip:#f1f0ec;--bar:#f59e0b}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#121214;--fg:#ececec;--muted:#9a9aa2;
--card:#1b1b1f;--border:#2c2c31;--accent:#fb923c;--pos:#4ade80;--neg:#f87171;--neu:#9a9aa2;--chip:#26262b;--bar:#f59e0b}}
:root[data-theme="dark"]{--bg:#121214;--fg:#ececec;--muted:#9a9aa2;--card:#1b1b1f;--border:#2c2c31;--accent:#fb923c;
--pos:#4ade80;--neg:#f87171;--neu:#9a9aa2;--chip:#26262b;--bar:#f59e0b}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:36px 0 12px}
.muted{color:var(--muted)}.pos{color:var(--pos)}.neg{color:var(--neg)}
.kacheln{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-top:20px}
.kachel{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px}
.kachel b{display:block;font-size:24px}
.tab{overflow-x:auto;background:var(--card);border:1px solid var(--border);border-radius:10px}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{padding:8px 10px;border-bottom:1px solid var(--border);text-align:left;white-space:nowrap}
th{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
tr:last-child td{border-bottom:0}td.r,th.r{text-align:right}
.balken{height:8px;background:var(--bar);border-radius:4px;min-width:2px}
.badge{font-size:12px;padding:1px 7px;border-radius:999px;white-space:nowrap;background:var(--chip)}
.badge.bullish{color:var(--pos)}.badge.bearish{color:var(--neg)}.badge.neutral{color:var(--neu)}
.chip{display:inline-block;font-size:12px;padding:1px 7px;border-radius:999px;background:var(--chip);margin:2px 4px 2px 0}
.coin{color:var(--accent);font-weight:600}
.story,.a{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:12px 14px;margin-bottom:10px}
.story h3,.a h3{font-size:16px;margin:4px 0}a{color:inherit}a:hover{color:var(--accent)}
.story ul{margin:6px 0 0;padding-left:18px;font-size:13px}
.meta{font-size:13px;color:var(--muted)}.a p{margin:4px 0 0;font-size:14px;color:var(--muted)}
.filter{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px;position:sticky;top:0;background:var(--bg);padding:8px 0;z-index:1}
.filter input,.filter select{font:inherit;padding:7px 10px;border:1px solid var(--border);border-radius:8px;
background:var(--card);color:var(--fg)}.filter input{flex:1;min-width:180px}
.stimmungsbalken{display:flex;height:10px;border-radius:5px;overflow:hidden;margin-top:8px}
.stimmungsbalken span:nth-child(1){background:var(--pos)}.stimmungsbalken span:nth-child(2){background:var(--neu);opacity:.4}
.stimmungsbalken span:nth-child(3){background:var(--neg)}
"""

JS = """
const q=document.getElementById('q'),fq=document.getElementById('fq'),fc=document.getElementById('fc'),
fs=document.getElementById('fs'),n=document.getElementById('n');
function filtern(){const t=q.value.trim().toLowerCase();let z=0;
for(const a of document.querySelectorAll('article.a')){const ok=(!t||a.dataset.t.includes(t))&&
(!fq.value||a.dataset.q===fq.value)&&(!fc.value||a.dataset.c.includes(' '+fc.value+' '))&&
(!fs.value||a.dataset.s===fs.value);a.hidden=!ok;if(ok)z++}n.textContent=z}
[q,fq,fc,fs].forEach(e=>e.addEventListener('input',filtern));
"""


def erzeuge(daten: dict) -> str:
    markt = daten["markt"]
    artikel = daten["artikel"]
    gesamt = max(1, markt["anzahl"])
    label = stimmung_label(markt["stimmung"])
    label_de = {"bullish": "bullish", "bearish": "bearish", "neutral": "neutral"}[label]

    # --- Coins ---
    coins = daten["coins"][:25]
    maximum = max((c["artikel"] for c in coins), default=1)
    coin_zeilen = "".join(
        f"<tr><td><span class='coin'>{escape(c['symbol'])}</span> <span class='muted'>{escape(c['name'])}</span></td>"
        f"<td class='r'>{_zahl(c['preis'])} €</td><td class='r'>{_prozent(c['aenderung_24h'])}</td>"
        f"<td class='r'>{_prozent(c['aenderung_7d'])}</td>"
        f"<td class='r'>{c['artikel']}</td><td style='width:22%'><div class='balken' "
        f"style='width:{c['artikel'] / maximum * 100:.0f}%'></div></td>"
        f"<td class='r'>{_vergleich(c)}</td>"
        f"<td>{_stimmung(c['stimmung'])}</td></tr>"
        for c in coins)

    # --- Storys ---
    storys = [s for s in daten["storys"] if s["anzahl_quellen"] >= 2][:15]
    story_html = "".join(
        f"<div class='story'><div class='meta'>{s['anzahl_quellen']} Quellen · {_zeit(s['erste'])} – "
        f"{_zeit(s['letzte'])} · {_stimmung(s['stimmung'])} "
        + "".join(f"<span class='chip coin'>{escape(c)}</span>" for c in s["coins"])
        + f"</div><h3><a href='{_link(s['link'])}' target='_blank' rel='noopener noreferrer'>"
        f"{escape(s['titel'])}</a></h3><ul>"
        + "".join(f"<li><a href='{_link(a['link'])}' target='_blank' rel='noopener noreferrer'>"
                  f"{escape(a['quelle'])}</a>: {escape(a['titel'])}</li>" for a in s["artikel"][:8])
        + "</ul></div>" for s in storys) or "<p class='muted'>Noch keine Story, über die mehrere Quellen berichten.</p>"

    # --- Artikel ---
    quellen = sorted({a["quelle"] for a in artikel})
    alle_coins = [c["symbol"] for c in daten["coins"]]
    artikel_html = "".join(
        f"<article class='a' data-q='{escape(a['quelle'])}' data-c=' {escape(a['coins'].replace(', ', ' '))} ' "
        f"data-s='{stimmung_label(a['stimmung'])}' "
        f"data-t='{escape((a['titel'] + ' ' + a['zusammenfassung']).lower())}'>"
        f"<div class='meta'>{_zeit(a['datum'])} · {escape(a['quelle'])} {_stimmung(a['stimmung'])} "
        + "".join(f"<span class='chip coin'>{escape(c)}</span>" for c in a["coins"].split(", ") if c)
        + f"</div><h3><a href='{_link(a['link'])}' target='_blank' rel='noopener noreferrer'>"
        f"{escape(a['titel'] or '(ohne Titel)')}</a></h3><p>{escape(a['zusammenfassung'][:300])}</p></article>"
        for a in artikel)

    optionen = lambda werte: "".join(f"<option>{escape(w)}</option>" for w in werte)  # noqa: E731

    return f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Krypto-News-Bericht</title><style>{CSS}</style></head><body><main>
<h1>Krypto-News-Bericht</h1>
<div class="muted">Letzte {daten['stunden']:g} Stunden · {_zeit(daten['von'])} bis {_zeit(daten['bis'])} ·
Kurse: CoinGecko{(' (' + _zeit(daten['kurs_stand']) + ')') if daten['kurs_stand'] else ''}</div>

<div class="kacheln">
 <div class="kachel"><span class="muted">Artikel</span><b>{markt['anzahl']}</b></div>
 <div class="kachel"><span class="muted">Quellen</span><b>{len(markt['quellen'])}</b></div>
 <div class="kachel"><span class="muted">Marktstimmung</span><b>{_stimmung(markt['stimmung'])}</b>
  <span class="muted">{label_de}</span></div>
 <div class="kachel"><span class="muted">▲ bullish / ● neutral / ▼ bearish</span>
  <b>{markt['bullish']} / {markt['neutral']} / {markt['bearish']}</b>
  <div class="stimmungsbalken"><span style="width:{markt['bullish'] / gesamt * 100:.1f}%"></span>
  <span style="width:{markt['neutral'] / gesamt * 100:.1f}%"></span>
  <span style="width:{markt['bearish'] / gesamt * 100:.1f}%"></span></div></div>
</div>

<h2>Meistgenannte Coins</h2>
<div class="tab"><table><thead><tr><th>Coin</th><th class="r">Kurs</th><th class="r">24 h</th><th class="r">7 T</th>
<th class="r">Artikel</th><th></th><th class="r">vs. davor</th><th>Stimmung</th></tr></thead>
<tbody>{coin_zeilen or '<tr><td colspan=8 class=muted>Keine Daten</td></tr>'}</tbody></table></div>

<h2>Top-Storys (mehrere Quellen berichten)</h2>
{story_html}

<h2>Alle Artikel (<span id="n">{len(artikel)}</span>)</h2>
<div class="filter"><input id="q" type="search" placeholder="Suchen …">
<select id="fq"><option value="">Alle Quellen</option>{optionen(quellen)}</select>
<select id="fc"><option value="">Alle Coins</option>{optionen(alle_coins)}</select>
<select id="fs"><option value="">Jede Stimmung</option><option value="bullish">bullish</option>
<option value="neutral">neutral</option><option value="bearish">bearish</option></select></div>
{artikel_html}
<p class="muted" style="margin-top:32px;font-size:13px">Stimmung = einfache Wortlisten-Analyse, keine Anlageberatung.</p>
</main><script>{JS}</script></body></html>"""
