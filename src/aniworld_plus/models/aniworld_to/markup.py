"""Read the current AniWorld markup used by its catalogue and player."""

import re
from datetime import date
from html import unescape


def attributes(tag):
    return {
        key.lower(): unescape(double or single)
        for key, double, single in re.findall(
            r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag
        )
    }


def text(html):
    return " ".join(unescape(re.sub(r"<[^>]*>", "", html)).split())


def class_content(html, tag, class_name):
    match = re.search(
        rf"""<{tag}\b[^>]*\sclass=["'][^"']*(?<![\w-]){re.escape(class_name)}(?![\w-])[^"']*["'][^>]*>(.*?)</{tag}>""",
        html,
        re.DOTALL,
    )
    return match[1] if match else ""


def language_flags(html):
    """Yield the legacy flag names used by the episode feed and season badges."""
    for kind, chip in re.findall(
        r'<span\b[^>]*class="lang-chip lang-chip--(dub|sub)"[^>]*>(.*?)</svg>',
        html,
        re.DOTALL,
    ):
        flag = re.search(r"#icon-flag-(german|english)\b", chip)
        if flag:
            yield ("japanese-" if kind == "sub" else "") + flag[1]


def upcoming(row):
    """The day an episode row is announced for, None for one that is out.

    ISO date, or "" when the site names no day. A row with a language is out.
    """
    opening = re.match(r"\s*<tr\b[^>]*>", row)
    classes = attributes(opening[0]).get("class", "").split() if opening else ()
    if "upcoming" not in classes or any(language_flags(row)):
        return None
    day = re.search(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(\d{4})(?!\d)", text(row))
    if not day:
        return ""
    try:
        return date(int(day[3]), int(day[2]), int(day[1])).isoformat()
    except ValueError:
        return ""


def announced(html):
    """The first day of a title without any episode yet, None if one is out."""
    rows = [
        row
        for row in re.findall(r"<tr\b[^>]*>.*?</tr>", html, re.DOTALL)
        if "episode-row" in row
    ]
    days = [upcoming(row) for row in rows]
    if not days or None in days:
        return None
    return min((day for day in days if day), default="")
