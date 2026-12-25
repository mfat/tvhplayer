"""The channels watched last, by source, kept under recent_channels in the config."""

MOST = 20
MOST_SOURCES = 50


def clean_recents(raw):
    """``raw`` from the config file as {source: [channel key, newest first]}."""
    if not isinstance(raw, dict):
        return {}
    kept = {}
    for source, keys in list(raw.items())[-MOST_SOURCES:]:
        if isinstance(source, str) and isinstance(keys, list):
            keys = list(dict.fromkeys(key for key in keys if isinstance(key, str) and key))[:MOST]
            if keys:
                kept[source] = keys
    return kept


def remember(recents, source, key):
    """Put a channel first among its source's. True when that changed anything."""
    if not source or not key:
        return False
    old = recents.get(source, [])
    new = [key, *(other for other in old if other != key)][:MOST]
    if new == old:
        return False
    # The source used last goes to the end, so the ones dropped are the oldest.
    recents.pop(source, None)
    recents[source] = new
    while len(recents) > MOST_SOURCES:
        del recents[next(iter(recents))]
    return True
