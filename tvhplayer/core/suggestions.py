"""What to offer while nothing plays: the last channel, and shows on channels the user likes. No Qt imports."""

import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

FAVORITES, RECENTS = 'favorites', 'recents'
GROUP = 'group:'
MOST = 2
# A show that ends sooner is not worth beginning, and one that begins later is not soon.
WORTH_SECONDS = 15 * 60
SOON_SECONDS = 30 * 60
# Channels of a group that are looked at.
MOST_OF_GROUP = 60
MOST_POSITIONS = 200
MOST_HIDDEN, MOST_DISMISSED = 500, 500
# A show that was put away is forgotten this long after it began.
DISMISSED_SECONDS = 24 * 3600


def clean_sources(raw):
    """Where shows are suggested from, as saved. Nothing chosen is a choice too."""
    if not isinstance(raw, list):
        return [FAVORITES, RECENTS]
    return list(dict.fromkeys(item for item in raw if item in (FAVORITES, RECENTS)
                              or isinstance(item, str) and item.startswith(GROUP) and len(item) > len(GROUP)))


def show_name(title):
    """The same for every airing of a show, however its title is written."""
    return ' '.join(str(title or '').split()).casefold()


def clean_hidden(raw):
    """Shows never to suggest again, by name."""
    names = [show_name(name) for name in raw if isinstance(name, str)] if isinstance(raw, list) else []
    return list(dict.fromkeys(name for name in names if name))[-MOST_HIDDEN:]


def clean_dismissed(raw, now=None):
    """Shows put away this once, as [name, start]. Those long over are left out."""
    since = (time.time() if now is None else now) - DISMISSED_SECONDS
    kept = [item for item in raw if isinstance(item, list) and len(item) == 2 and isinstance(item[0], str)
            and type(item[1]) is int and item[1] > since] if isinstance(raw, list) else []
    return kept[-MOST_DISMISSED:]


@dataclass(frozen=True)
class Liked:
    """A channel to suggest shows from, and why."""

    channel: object
    why: str
    now: Optional[object] = None
    next: Optional[object] = None


@dataclass(frozen=True)
class Show:
    title: str
    line: str
    channel: object
    start: int
    stop: int
    event: object = None
    # Where it is on and why it is offered, which ``line`` says together.
    where: str = ''
    why: str = ''


@dataclass
class Suggestions:
    on_now: List[Show] = field(default_factory=list)
    soon: List[Show] = field(default_factory=list)


def is_on(event, now):
    return event is not None and event.start <= now and (not event.stop or event.stop > now)


def suggest(liked, last_key, key_of, now, unwanted=lambda show: False, most=MOST) -> Suggestions:
    """``liked`` in the order of preference, without the shows that are ``unwanted``. The last channel is offered by itself, so only what follows on it counts."""
    result, seen = Suggestions(), set()
    soon = []
    for item in liked:
        key = key_of(item.channel)
        if key in seen:
            continue
        seen.add(key)
        line = f'{item.channel.name} · {item.why}'
        current, following = item.now, item.next
        if (key != last_key and is_on(current, now) and current.stop and current.stop - now >= WORTH_SECONDS
                and len(result.on_now) < most and not unwanted(current)):
            result.on_now.append(Show(current.title, line, item.channel, current.start, current.stop, current,
                                      item.channel.name, item.why))
        if following is not None and 0 < following.start - now <= SOON_SECONDS and not unwanted(following):
            soon.append(Show(following.title, line, item.channel, following.start, following.stop, following,
                             item.channel.name, item.why))
    result.soon = sorted(soon, key=lambda show: show.start)[:most]
    return result


def left_words(show, now):
    return f'{max(1, (show.stop - now + 59) // 60)} min left'


def starts_words(start, now) -> Tuple[str, bool]:
    """When it begins, and whether that is so soon that the seconds are counted."""
    left = int(start - now)
    if left <= 0:
        return 'Starts now', True
    if left < WORTH_SECONDS:
        return f'Starts in {left // 60:02d}:{left % 60:02d}', True
    return f"Starts at {time.strftime('%H:%M', time.localtime(start))}", False


def starts_parts(start, now) -> Tuple[str, str, bool]:
    """The time it begins at, how long until then, and whether that is so soon that the seconds are counted."""
    left = int(start - now)
    clock = time.strftime('%H:%M', time.localtime(start))
    if left <= 0:
        return clock, 'now', True
    if left < WORTH_SECONDS:
        return clock, f'in {left // 60}:{left % 60:02d}', True
    minutes = (left + 59) // 60
    if minutes < 60:
        return clock, f'in {minutes} min', False
    return clock, f'in {minutes // 60} h {minutes % 60:02d} min', False


# Where recordings were left

def clean_positions(raw):
    if not isinstance(raw, dict):
        return {}
    kept = {key: value for key, value in raw.items() if isinstance(key, str) and isinstance(value, list) and len(value) == 2
            and all(isinstance(part, (int, float)) and not isinstance(part, bool) for part in value) and 0 < value[0] < value[1]}
    return dict(list(kept.items())[-MOST_POSITIONS:])


def keep_position(positions, key, seconds, length):
    """Remember where a recording was left. One only begun, or seen to its end, begins again. True when that changed."""
    old = positions.pop(key, None)
    if length and 30 <= seconds < length - max(30, length * 0.03):
        positions[key] = [int(seconds), int(length)]
        while len(positions) > MOST_POSITIONS:
            del positions[next(iter(positions))]
    return positions.get(key) != old
