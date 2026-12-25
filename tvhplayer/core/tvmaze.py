"""A picture and a description of a show, from TVmaze. No Qt imports.

Only the name of the show is sent. What was found is kept on this computer,
and that nothing was, so a show is asked for once in a while and not each time.
https://www.tvmaze.com/api: at least 20 calls in 10 seconds are allowed, and
the data is CC BY-SA, for which the app names TVmaze in About.
"""

import hashlib
import html
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import requests

from .proxy import configure_session
from .teams import plain_words

SEARCH = 'https://api.tvmaze.com/search/shows'
PICTURES = ('https://static.tvmaze.com/',)
FOUND_SECONDS = 30 * 24 * 3600
NOTHING_SECONDS = 7 * 24 * 3600
PICTURE_AGAIN_SECONDS = 3600
MOST = 500
MOST_PICTURE_BYTES = 3 * 1024 * 1024
# Far below what is allowed, and longer when TVmaze asks for it.
BETWEEN_SECONDS = 1.0
PAUSE_SECONDS = 60
# Names that say what kind of program it is. A show called the same would be another one.
_ANY = frozenset({('news',), ('sport',), ('sports',), ('weather',), ('movie',), ('film',), ('football',), ('music',), ('cartoon',),
                  ('cartoons',), ('documentary',), ('teleshopping',), ('evening', 'news'), ('to', 'be', 'announced'), ('off', 'air')})


class Busy(Exception):
    """TVmaze asked to wait."""


@dataclass(frozen=True)
class Found:
    about: str = ''
    picture: str = ''


NOTHING = Found()


def show_name(title):
    """The name of the show in a guide's title, without the year, the episode or a mark such as (new). '' for one not to look up."""
    name = re.sub(r'\s*[(\[][^)\]]*[)\]]', '', title or '')
    name = re.sub(r'^(?:new|live|premiere)\s*:\s*', '', name, flags=re.IGNORECASE)
    name = re.split(r'\s+(?:S\d+\s*E\d+|season\s+\d+|series\s+\d+|episode\s+\d+|ep\.?\s*\d+)\b', name, flags=re.IGNORECASE)[0]
    name = ' '.join(name.split()).strip(' -–:,')
    words = plain_words(name)
    return name[:100] if words and words not in _ANY and len(''.join(words)) > 2 else ''


def _same(name, other):
    drop = lambda words: words[1:] if len(words) > 1 and words[0] in ('the', 'a', 'an') else words
    return drop(plain_words(name)) == drop(plain_words(other))


def pick(name, answer):
    """The show called just that, or None. TVmaze gives those that are only alike too."""
    for item in answer if isinstance(answer, list) else []:
        show = item.get('show') if isinstance(item, dict) else None
        if isinstance(show, dict) and isinstance(show.get('name'), str) and _same(name, show['name']):
            return show
    return None


def plain_text(markup):
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', markup or '')).split())


class ShowCache:
    """``folder`` keeps what was found. ``find`` blocks, for a worker; one runs at a time."""

    def __init__(self, folder, session=None, clock=time.time, wait=time.sleep):
        self.folder = Path(folder)
        self._session, self._clock, self._wait = session, clock, wait
        self._lock = threading.Lock()
        self._known = None
        self._next, self._paused = 0.0, 0.0

    @property
    def _file(self):
        return self.folder / 'shows.json'

    def _load(self):
        if self._known is None:
            try:
                saved = json.loads(self._file.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                saved = {}
            self._known = {key: value for key, value in saved.items() if isinstance(value, list) and len(value) == 3
                           and isinstance(value[0], (int, float)) and all(isinstance(text, str) for text in value[1:])
                           } if isinstance(saved, dict) else {}
        return self._known

    def _save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        gone = sorted(self._known, key=lambda key: self._known[key][0])[:-MOST]
        for key in gone:
            picture = self._known.pop(key)[2]
            if picture:
                (self.folder / picture).unlink(missing_ok=True)
        part = self._file.with_suffix('.part')
        part.write_text(json.dumps(self._known, ensure_ascii=False), encoding='utf-8')
        os.replace(part, self._file)

    def find(self, title):
        """What there is about the show in ``title``. Raises when TVmaze could not be asked."""
        name = show_name(title)
        if not name:
            return NOTHING
        key = ' '.join(plain_words(name))
        with self._lock:
            known, now = self._load(), self._clock()
            kept = known.get(key)
            if kept is not None and 0 <= now - kept[0] < (FOUND_SECONDS if kept[1] or kept[2] else NOTHING_SECONDS):
                path = self.folder / kept[2] if kept[2] else None
                return Found(kept[1], str(path) if path is not None and path.is_file() else '')
            session = self._session
            if session is None:
                session = requests.Session()
                configure_session(session, SEARCH)
            try:
                show = pick(name, self._get(session, SEARCH, {'q': name}).json())
                about, picture, when = '', '', int(now)
                if show is not None:
                    about = plain_text(show.get('summary') if isinstance(show.get('summary'), str) else '')
                    try:
                        picture = self._picture(session, (show.get('image') or {}).get('medium'))
                    except (requests.RequestException, OSError, ValueError, Busy) as error:
                        # The description is good without it. Not kept as a show that has none.
                        print(f'Debug: Could not load the picture of a show: {type(error).__name__}')
                        when -= FOUND_SECONDS - PICTURE_AGAIN_SECONDS
            finally:
                if self._session is None:
                    session.close()
            known[key] = [when, about, picture]
            self._save()
            return Found(about, str(self.folder / picture) if picture else '')

    def _get(self, session, address, params=None):
        now = self._clock()
        if now < self._paused:
            raise Busy('TVmaze asked to wait')
        if now < self._next:
            self._wait(self._next - now)
        self._next = self._clock() + BETWEEN_SECONDS
        # No name of the app's user, only of the app.
        answer = session.get(address, params=params, timeout=(5, 10), headers={'User-Agent': 'TVHplayer'}, stream=True)
        try:
            if answer.status_code == 429:
                try:
                    pause = min(3600, max(PAUSE_SECONDS, int(answer.headers.get('Retry-After', 0))))
                except ValueError:
                    pause = PAUSE_SECONDS
                self._paused = self._clock() + pause
                raise Busy('TVmaze asked to wait')
            answer.raise_for_status()
            data = answer.raw.read(MOST_PICTURE_BYTES + 1, decode_content=True)
        finally:
            answer.close()
        if len(data) > MOST_PICTURE_BYTES:
            raise ValueError('Too large an answer')
        return _Answer(data)

    def _picture(self, session, address):
        """The name of the file the picture is kept in, or '' when the show has none."""
        if not isinstance(address, str) or not address.startswith(PICTURES):
            return ''
        data = self._get(session, address).data
        if not data.startswith((b'\xff\xd8', b'\x89PNG', b'GIF8', b'RIFF')):
            return ''
        self.folder.mkdir(parents=True, exist_ok=True)
        name = hashlib.sha256(address.encode()).hexdigest()[:32]
        (self.folder / name).write_bytes(data)
        return name


class _Answer:
    def __init__(self, data):
        self.data = data

    def json(self):
        return json.loads(self.data)
