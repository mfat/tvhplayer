"""Programs the user wants to be told of before they begin. No Qt imports."""

from dataclasses import asdict, dataclass
from typing import List

# Told this long before it begins, and still when that was missed by a little.
AHEAD_SECONDS = 60
LATE_SECONDS = 15 * 60
MOST = 100
# A guide that changed by up to this much is about the same program.
MOVED_SECONDS = 2 * 60 * 60


@dataclass(frozen=True)
class Reminder:
    source: str
    channel: str
    name: str
    title: str
    start: int
    stop: int = 0

    def is_for(self, source, channel, title, start):
        return (self.source, self.channel, self.title) == (source, channel, title) and abs(self.start - start) <= LATE_SECONDS


def clean_reminders(raw):
    """As saved in the config: a list of dicts, those that are not whole left out."""
    kept = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        texts, times = [item.get(key) for key in ('source', 'channel', 'name', 'title')], [item.get('start'), item.get('stop', 0)]
        if all(isinstance(text, str) for text in texts) and all(texts) and all(type(when) is int and when >= 0 for when in times):
            kept.append(asdict(Reminder(*texts, *times)))
    return kept[-MOST:]


def due(reminders: List[Reminder], now):
    """``(those to tell of now, those to keep)``. One that is long past is in neither."""
    tell, keep = [], []
    for item in reminders:
        if item.start - AHEAD_SECONDS > now:
            keep.append(item)
        elif now < min(item.stop or item.start + LATE_SECONDS, item.start + LATE_SECONDS):
            tell.append(item)
    return tell, keep


def follow_guide(reminders: List[Reminder], source, now_next, now):
    """The same reminders, moved to where the guide has their programs by now."""
    moved = []
    for item in reminders:
        entry = now_next.get(item.channel) if item.source == source else None
        event = next((event for event in (entry.next, entry.now) if event is not None and event.title == item.title
                      and abs(event.start - item.start) <= MOVED_SECONDS), None) if entry is not None else None
        # Not into the past: then it is told of as it was.
        if event is not None and event.start != item.start and event.start > now:
            item = Reminder(item.source, item.channel, item.name, item.title, int(event.start), int(event.stop or 0))
        moved.append(item)
    return moved


def words(item: Reminder, now):
    if item.start <= now:
        return f'{item.title} is on now on {item.name}'
    return f'{item.title} starts in a minute on {item.name}'
