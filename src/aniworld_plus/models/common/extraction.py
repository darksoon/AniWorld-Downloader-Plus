"""Shared helpers for reading episode players and resolving streams."""

from html.parser import HTMLParser

from ...config import INVERSE_LANG_LABELS, LANG_KEY_MAP


class _PlayerButtonParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.buttons = []

    def handle_starttag(self, tag, attrs):
        if tag != "button":
            return
        attributes = dict(attrs)
        if attributes.get("data-play-url") and attributes.get("data-provider-name"):
            self.buttons.append(attributes)


def player_buttons(html):
    """Read each hoster's link and attributes from its own button."""
    parser = _PlayerButtonParser()
    parser.feed(html)
    return parser.buttons


def require_provider_link(episode):
    """Look up the selected language and hoster, raising when the link is missing."""
    language = episode.selected_language
    provider = episode.selected_provider
    link = episode.provider_link(language, provider)
    if link is None:
        raise ValueError(
            f"Language '{language}' with provider '{provider}' is not available for "
            f"episode: {episode.url}"
        )
    return link


def _dubbed_provider_bucket(episode):
    """The hosters of the selected language, never those of another one: the
    file would be saved and tagged as something it is not."""
    label = INVERSE_LANG_LABELS.get(episode.selected_language)
    return (episode.provider_data or {}).get(LANG_KEY_MAP.get(label)) or {}


def dubbed_provider_link(episode, language=None, provider=None):
    """Look up a hoster in a model that loads providers for its selected dub."""
    if provider is None:
        provider = episode.selected_provider
    bucket = _dubbed_provider_bucket(episode)
    return bucket.get(provider) or bucket.get(str(provider).upper())


def available_dubbed_providers(episode, language=None):
    return tuple(_dubbed_provider_bucket(episode))


def resolve_stream_url(episode):
    """Resolve a provider URL and reject missing extractors or empty results."""
    from ...extractors import provider_functions

    provider = episode.selected_provider
    extractor = provider_functions.get(f"get_direct_link_from_{provider.lower()}")
    if extractor is None:
        raise ValueError(f"The provider '{provider}' is not yet implemented.")
    # Keep extractor failures separate from a missing registry entry.
    stream = extractor(episode.provider_url)
    if not isinstance(stream, str) or not stream:
        raise ValueError(f"Provider {provider} returned no stream URL")
    from urllib.parse import urlsplit

    parts = urlsplit(stream.strip())
    # Only a web address: never a local path, "concat:" or a player option
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"Provider {provider} returned no web stream URL")
    return stream.strip()
