"""Film series: which parts of a series are missing next to the films on disk.

The numbers come from the library itself (movie.nfo or an id in the folder
name), the parts of a series from Wikidata. It needs no key, and all it is ever
sent are film numbers. Its series are mixed with lists ("films by Pixar") and
shared universes, so only real film series count (see ``_is_series``). About a
third of the films have no series there but name the film before or after them;
those links fill the gap.

Nothing is asked before somebody opens the section, nothing is downloaded.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from ..logger import get_logger
from . import db, media, paths

logger = get_logger(__name__)

ENDPOINT = "https://query.wikidata.org/sparql"
MAX_AGE = 7 * 24 * 3600
RETRY_AFTER = 15 * 60  # an automatic retry after a failed run
CHUNK = 250
PAUSE = 1.0
STEPS = 6  # how far the before/after links are followed
MAX_PARTS = 20  # more is a studio or a character, not a series
MAX_CHAIN = 12
MAX_FRANCHISE = 7

ERRORS = {
    "offline": "Wikidata could not be reached.",
    "busy": "Wikidata is busy, please try again later.",
    "failed": "The film series could not be read.",
}

# what a Wikidata entry is ("instance of")
_SERIES_KINDS = {
    "Q24856",  # film series
    "Q56884562",  # anime film series
    "Q117467246",  # animated film series
    "Q117467240",  # animated television film series
}
_SERIES_WORDS = re.compile(
    r"\bfilm (?:series|trilogy|duology|tetralogy|pentalogy|franchise)$"
    r"|^(?:trilogy|tetralogy|pentalogy|media franchise)$"
)
_NO_SERIES_WORDS = re.compile(
    r"\blist\b|universe|\bbrand\b|portrayal|television series|unfinished"
)
_FILM_WORDS = re.compile(r"\bfilm\b|\bfilm project\b")
_NO_FILM_WORDS = re.compile(
    r"\bshort\b|series|unfinished|abandoned|cancelled|\blist\b|trilogy|franchise"
    r"|video game|television special|soundtrack|pornographic"
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS homelab_film_series (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
)
"""

_lock = threading.Lock()
_state = {"running": False, "error": None, "tried": 0.0}


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------
def _load(key, default):
    with db.get_db() as conn:
        conn.execute(_SCHEMA)
        row = conn.execute(
            "SELECT value FROM homelab_film_series WHERE key = ?", (key,)
        ).fetchone()
    try:
        return json.loads(row[0]) if row else default
    except ValueError:
        return default


def _save(key, value):
    with db.get_db() as conn:
        conn.execute(_SCHEMA)
        conn.execute(
            "INSERT INTO homelab_film_series (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# The library
# ---------------------------------------------------------------------------
def owned():
    """[{imdb, tmdb, set, folder}] of every film folder that has a number."""
    films = []
    seen = set()
    for base in paths.scan_bases():
        try:
            folders = sorted(e.path for e in os.scandir(base) if e.is_dir())
        except OSError:
            continue
        for folder in folders:
            if folder in seen:
                continue
            seen.add(folder)
            ids = media.film_ids(folder)
            if ids["imdb"] or ids["tmdb"]:
                films.append({**ids, "folder": Path(folder).name})
    return films


# ---------------------------------------------------------------------------
# Wikidata
# ---------------------------------------------------------------------------
class _SourceError(Exception):
    """``args[0]`` is a key of ERRORS."""


def _ask(query):
    import niquests

    for attempt in range(3):
        try:
            response = niquests.post(
                ENDPOINT,
                data={"query": query},
                headers={
                    "Accept": "application/sparql-results+json",
                    "User-Agent": "film-series-check/1.0",
                },
                timeout=70,
            )
        except Exception as exc:
            logger.info("film series: %s", exc)
            if attempt == 2:
                raise _SourceError("offline") from exc
            time.sleep(5)
            continue
        if response.status_code == 200:
            try:
                rows = response.json()["results"]["bindings"]
            except (ValueError, KeyError, TypeError) as exc:
                raise _SourceError("failed") from exc
            time.sleep(PAUSE)
            return [{k: v["value"] for k, v in row.items()} for row in rows]
        if response.status_code not in (429, 500, 502, 503, 504):
            break
        try:
            wait = int(response.headers.get("Retry-After") or 10)
        except ValueError:
            wait = 10
        if attempt < 2:
            time.sleep(min(wait, 60))
    raise _SourceError("busy" if response.status_code != 400 else "failed")


# A title that is the same everywhere is stored once, as language "mul"
_LABELS = (
    'OPTIONAL {{ {item} rdfs:label ?de FILTER(lang(?de)="de") }} '
    'OPTIONAL {{ {item} rdfs:label ?en FILTER(lang(?en)="en") }} '
    'OPTIONAL {{ {item} rdfs:label ?mul FILTER(lang(?mul)="mul") }} '
)


def _label(entry, row):
    for key in ("de", "en"):
        name = row.get(key) or row.get("mul") or ""
        # now and then somebody pastes an item number into the title
        if name and not re.search(r"\bQ\d{5,}", name):
            entry[key] = name


def _entity(url):
    return url.rsplit("/", 1)[-1]


def _chunks(values):
    values = sorted(values)
    for start in range(0, len(values), CHUNK):
        yield values[start : start + CHUNK]


def _items(values):
    return " ".join(f"wd:{value}" for value in values)


def _find_films(films):
    """{entity} of the films on disk, by IMDb and otherwise TMDB number."""
    found = set()
    imdb = {f["imdb"] for f in films if f["imdb"]}
    tmdb = {f["tmdb"] for f in films if f["tmdb"] and not f["imdb"]}
    for prop, numbers in (("P345", imdb), ("P4947", tmdb)):
        for chunk in _chunks(numbers):
            values = " ".join(f'"{n}"' for n in chunk)
            for row in _ask(
                f"SELECT ?f WHERE {{ VALUES ?i {{ {values} }} ?f wdt:{prop} ?i }}"
            ):
                found.add(_entity(row["f"]))
    return found


def _series_of(entities):
    """{series: {films, kinds, collection, de, en}} the given films belong to."""
    series = {}
    for chunk in _chunks(entities):
        for row in _ask(
            "SELECT ?f ?s ?k ?kl ?c ?de ?en ?mul WHERE { VALUES ?f { "
            + _items(chunk)
            + " } ?f wdt:P179 ?s . "
            'OPTIONAL { ?s wdt:P31 ?k . ?k rdfs:label ?kl FILTER(lang(?kl)="en") } '
            "OPTIONAL { ?s wdt:P11805 ?c } " + _LABELS.format(item="?s") + "}"
        ):
            entry = series.setdefault(
                _entity(row["s"]),
                {"kinds": {}, "collection": "", "de": "", "en": ""},
            )
            if row.get("k"):
                entry["kinds"][_entity(row["k"])] = row.get("kl", "")
            entry["collection"] = row.get("c") or entry["collection"]
            _label(entry, row)
    return series


def _is_series(entry):
    """A film series, not a list, a studio's films or a shared universe."""
    words = [w.lower() for w in entry["kinds"].values()]
    if any(_NO_SERIES_WORDS.search(w) for w in [*words, entry["en"].lower()]):
        return False
    return bool(
        entry["collection"]
        or _SERIES_KINDS & set(entry["kinds"])
        or any(_SERIES_WORDS.search(w) for w in words)
    )


def _limit(entry):
    """A mere "media franchise" also holds every film with the character."""
    words = [w.lower() for w in entry["kinds"].values()]
    return MAX_PARTS if any("film" in w for w in words) else MAX_FRANCHISE


def _members(series):
    """{series: {film entity}}"""
    members = defaultdict(set)
    for chunk in _chunks(series):
        for row in _ask(
            "SELECT ?s ?f WHERE { VALUES ?s { " + _items(chunk) + " } ?f wdt:P179 ?s }"
        ):
            members[_entity(row["s"])].add(_entity(row["f"]))
    return members


def _links(entities):
    """{film: {films right before or after it}}, followed for a few steps."""
    links = defaultdict(set)
    todo, seen = set(entities), set()
    for _step in range(STEPS):
        todo -= seen
        if not todo:
            break
        seen |= todo
        following = set()
        for chunk in _chunks(todo):
            for row in _ask(
                "SELECT ?a ?b WHERE { VALUES ?a { "
                + _items(chunk)
                + " } { ?a wdt:P155 ?b } UNION { ?a wdt:P156 ?b } "
                "UNION { ?b wdt:P155 ?a } UNION { ?b wdt:P156 ?a } "
                "?b wdt:P345 ?i }"
            ):
                a, b = _entity(row["a"]), _entity(row["b"])
                links[a].add(b)
                links[b].add(a)
                following.add(b)
        todo = following
    return links


def _details(entities):
    """{film: {imdb, tmdb, de, en, date}}; what is no full film is left out."""
    found = {}
    for chunk in _chunks(entities):
        for row in _ask(
            "SELECT ?f ?i ?t ?kl ?d ?p ?de ?en ?mul WHERE { VALUES ?f { "
            + _items(chunk)
            + " } OPTIONAL { ?f wdt:P345 ?i } OPTIONAL { ?f wdt:P4947 ?t } "
            'OPTIONAL { ?f wdt:P31/rdfs:label ?kl FILTER(lang(?kl)="en") } '
            "OPTIONAL { ?f p:P577 ?ds . ?ds a wikibase:BestRank ; psv:P577 ?dv . "
            "?dv wikibase:timeValue ?d ; wikibase:timePrecision ?p } "
            + _LABELS.format(item="?f")
            + "}"
        ):
            film = found.setdefault(
                _entity(row["f"]),
                {
                    "imdb": [],
                    "tmdb": [],
                    "kinds": set(),
                    "de": "",
                    "en": "",
                    "date": "",
                },
            )
            for key, name in (("imdb", "i"), ("tmdb", "t")):
                if row.get(name) and row[name] not in film[key]:
                    film[key].append(row[name])
            film["kinds"].add(row.get("kl", "").lower())
            _label(film, row)
            date = _date(row.get("d", ""), row.get("p", ""))
            if date and (not film["date"] or _sort(date) < _sort(film["date"])):
                film["date"] = date
    films = {}
    for entity, film in found.items():
        kinds = film.pop("kinds")
        if not any(_FILM_WORDS.search(k) for k in kinds) or any(
            _NO_FILM_WORDS.search(k) for k in kinds
        ):
            continue
        if film["de"] or film["en"]:
            films[entity] = film
    return films


def _date(value, precision):
    """'2027-05-01', '2027-05' or '2027', as exact as the source is."""
    match = re.match(r"(\d{4})-(\d\d)-(\d\d)", value)
    if not match:
        return ""
    length = {"11": 10, "10": 7, "9": 4}.get(precision, 0)
    return match[0][:length]


def _sort(date):
    """A date for comparing; one without a day counts as the end of its span."""
    if not date:
        return "9999"
    return date + "-12-31"[len(date) - 4 :] if len(date) < 10 else date


# ---------------------------------------------------------------------------
# Putting the series together
# ---------------------------------------------------------------------------
def _components(links, start):
    groups, seen = [], set()
    for entity in sorted(start):
        if entity in seen:
            continue
        group, todo = set(), [entity]
        while todo:
            current = todo.pop()
            if current in group:
                continue
            group.add(current)
            todo.extend(links.get(current, ()))
        seen |= group
        groups.append(group)
    return groups


def fetch(films):
    """Everything Wikidata knows about the series of these films."""
    mine = _find_films(films)
    series = {k: v for k, v in _series_of(mine).items() if _is_series(v)}
    members = _members(series)
    placed = set().union(*members.values()) if members else set()
    links = _links(mine - placed)
    chained = _components(links, (mine - placed) & set(links))
    details = _details(
        set().union(*members.values(), *(g for g in chained if len(g) <= MAX_CHAIN * 2))
        if members or chained
        else set()
    )

    groups = []
    for entity, entry in series.items():
        parts = {f for f in members[entity] if f in details}
        # a film that is only linked to a part of the series belongs to it too
        parts |= {
            f for f in mine - placed if f in details and links.get(f, set()) & parts
        }
        if len(parts) < 2 or (len(parts) > _limit(entry) and not entry["collection"]):
            continue
        groups.append(
            {
                "id": entity,
                "de": entry["de"],
                "en": entry["en"],
                "sure": bool(entry["collection"]),
                "parts": parts,
            }
        )
    in_series = set().union(*(g["parts"] for g in groups)) if groups else set()
    for group in chained:
        parts = {f for f in group if f in details}
        if not 2 <= len(parts) <= MAX_CHAIN or parts & in_series:
            continue
        first = min(parts, key=lambda f: (_sort(details[f]["date"]), f))
        groups.append(
            {"id": f"{first}+", "de": "", "en": "", "sure": False, "parts": parts}
        )

    # Every film on disk stands for its closest series only: the smallest one,
    # so "The Hobbit" and not all of Middle-earth
    chosen = set()
    for film in mine:
        fitting = [g for g in groups if film in g["parts"]]
        if fitting:
            chosen.add(min(fitting, key=lambda g: (len(g["parts"]), g["id"]))["id"])
    return [
        {
            "id": g["id"],
            "de": g["de"],
            "en": g["en"],
            "chain": g["id"].endswith("+"),
            "parts": sorted(
                (details[f] for f in g["parts"]),
                key=lambda d: (_sort(d["date"]), d["de"] or d["en"]),
            ),
        }
        for g in groups
        if g["id"] in chosen
    ]


_NAME_TAIL_RE = re.compile(
    r"\s*\((?:film|media)[^)]*\)$|\s+(?:film series|films)$"
    r"|[\s-]+(?:Filmreihe|Reihe|Collection|Filme)$",
    re.IGNORECASE,
)


def _name(group, sets, language):
    """The series' name, without the "(film series)" Wikidata appends."""
    order = ("de", "en") if language == "de" else ("en", "de")
    # the library's own name for it reads best, if its films agree on one
    # and it does not mean a small part of the series only
    agreed = len(set(sets)) == 1 and len(sets) * 5 >= len(group["parts"]) * 2
    name = sets[0] if agreed else ""
    name = name or next((group[k] for k in order if group[k]), "")
    if not name and sets:
        name = max(sorted(set(sets)), key=sets.count)
    if not name:
        first = group["parts"][0]
        name = next((first[k] for k in order if first[k]), "")
    return _NAME_TAIL_RE.sub("", name) or name


def overview(language="de"):
    """The state for the page. Reads the disk and the store, never the network."""
    films = owned()
    stored = _load("data", None)
    hidden = set(_load("hidden", []))
    imdb = {f["imdb"]: f for f in films if f["imdb"]}
    tmdb = {f["tmdb"]: f for f in films if f["tmdb"]}
    uses_sets = any(f["set"] for f in films)
    today = datetime.now(UTC).strftime("%Y-%m-%d")

    groups = (stored or {}).get("series", [])
    listed = {i for g in groups for p in g["parts"] for i in (*p["imdb"], *p["tmdb"])}
    loose = defaultdict(list)  # films Wikidata does not count to any series
    for film in films:
        if film["set"] and not {film["imdb"], film["tmdb"]} & listed:
            loose[film["set"]].append(film)

    series = []
    for group in groups:
        parts, sets, have = [], [], 0
        for part in group["parts"]:
            film = next((imdb[i] for i in part["imdb"] if i in imdb), None) or next(
                (tmdb[t] for t in part["tmdb"] if t in tmdb), None
            )
            if film:
                state = "have"
                have += 1
                if film["set"]:
                    sets.append(film["set"])
            else:
                state = "missing" if _sort(part["date"]) <= today else "upcoming"
            german, english = part["de"], part["en"]
            title = (german or english) if language == "de" else (english or german)
            parts.append(
                {
                    "title": title,
                    "other": next((t for t in (german, english) if t != title), ""),
                    "date": part["date"],
                    "imdb": part["imdb"][0] if part["imdb"] else "",
                    "state": state,
                }
            )
        # A crossover also names a film before it. Where the library knows its
        # collections (Jellyfin, tinyMediaManager), one of the films needs one.
        if not have or (group["chain"] and uses_sets and not sets):
            continue
        for film in (f for name in sorted(set(sets)) for f in loose.pop(name, [])):
            have += 1
            parts.append(
                {
                    "title": re.sub(r"\s*\(\d{4}\)$", "", film["folder"]),
                    "other": "",
                    "date": next(iter(re.findall(r"\((\d{4})\)$", film["folder"])), ""),
                    "imdb": film["imdb"],
                    "state": "have",
                }
            )
        parts.sort(key=lambda p: _sort(p["date"]))
        series.append(
            {
                "id": group["id"],
                "name": _name(group, sets, language),
                "plain": _name(group, [], language),
                "hidden": group["id"] in hidden,
                "have": have,
                "missing": sum(p["state"] == "missing" for p in parts),
                "upcoming": sum(p["state"] == "upcoming" for p in parts),
                "parts": parts,
            }
        )
    names = [s["name"] for s in series]
    for entry in series:  # "American Pie" and its spin-offs share one name there
        plain = entry.pop("plain")
        if names.count(entry["name"]) > 1:
            entry["name"] = plain
    series.sort(key=lambda s: s["name"].casefold())

    asked = set((stored or {}).get("asked", []))
    now = time.time()
    due = bool(films) and (
        not stored
        or now - stored["time"] > MAX_AGE
        or any((f["imdb"] or f["tmdb"]) not in asked for f in films)
    )
    with _lock:
        state = dict(_state)
    return {
        "series": series,
        "films": len(films),
        "running": state["running"],
        "error": ERRORS.get(state["error"]),
        "error_code": state["error"],
        "checked_at": stored["time"] if stored else None,
        "due": due and not state["running"] and now - state["tried"] > RETRY_AFTER,
    }


def hide(series_id, hidden):
    """Take a series off the page or bring it back. False for an unknown one."""
    known = {g["id"] for g in (_load("data", None) or {}).get("series", [])}
    with _lock:
        entries = set(_load("hidden", []))
        if series_id not in known | entries:
            return False
        if hidden:
            entries.add(series_id)
        else:
            entries.discard(series_id)
        _save("hidden", sorted(entries))
    return True


def refresh():
    """Ask Wikidata again. An old result stays when that fails."""
    error = None
    try:
        films = owned()
        if films:
            series = fetch(films)
            _save(
                "data",
                {
                    "time": time.time(),
                    "asked": sorted({f["imdb"] or f["tmdb"] for f in films}),
                    "series": series,
                },
            )
    except _SourceError as exc:
        error = exc.args[0]
    except Exception:
        logger.exception("film series: refresh failed")
        error = "failed"
    finally:
        with _lock:
            _state.update(running=False, error=error, tried=time.time())
    return error is None


def start_refresh():
    """False when a run is already under way."""
    with _lock:
        if _state["running"]:
            return False
        _state.update(running=True, error=None)
    threading.Thread(target=refresh, name="film-series", daemon=True).start()
    return True
