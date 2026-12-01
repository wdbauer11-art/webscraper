"""Volltext: lädt die Artikelseite und zieht mit trafilatura den eigentlichen Artikeltext heraus."""

from __future__ import annotations

import json
from typing import Callable

import trafilatura

from .netz import Client


def extrahiere(inhalt: bytes, url: str) -> dict | None:
    try:
        roh = trafilatura.extract(
            inhalt, url=url, output_format="json", with_metadata=True,
            include_comments=False, include_tables=False, favor_precision=True, deduplicate=True,
        )
    except Exception:
        return None
    if not roh:
        return None
    try:
        d = json.loads(roh)
    except ValueError:
        return None
    tags = d.get("tags") or d.get("categories") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    return {
        "text": (d.get("text") or "").strip(),
        "titel": (d.get("title") or "").strip(),
        "autor": (d.get("author") or "").strip(),
        "datum": d.get("date"),
        "tags": tags,
    }


def lade_domain(client: Client, auftraege: list[tuple[int, str]],
                weiter: Callable[[], None]) -> list[tuple[int, str, dict | None]]:
    """Lädt alle Artikel EINER Website nacheinander (der Client sorgt für die Pausen)."""
    ergebnisse = []
    for artikel_id, link in auftraege:
        a = client.get(link)
        if a.ok:
            daten = extrahiere(a.inhalt, a.url)
            ergebnisse.append((artikel_id, "ok" if daten else "leer", daten))
        else:
            ergebnisse.append((artikel_id, a.grund, None))
        weiter()
    return ergebnisse
