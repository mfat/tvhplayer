"""Which online guides may be used, and the log of what was done with them. No Qt imports."""

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

EPGSHARE, IPTV_EPG = 'epgshare01', 'iptv-epg'
# (key, name, website, how the addresses of its guides begin)
SERVICES = (
    (IPTV_EPG, 'iptv-epg.org', 'https://iptv-epg.org', 'https://iptv-epg.org/files/'),
    (EPGSHARE, 'epgshare01', 'https://epgshare01.online', 'https://epgshare01.online/epgshare01/'),
)
ALL_SERVICES = tuple(key for key, *_rest in SERVICES)
MOST_LOG_BYTES = 512 * 1024
MOST_REMOVED = 500


def service_of(location):
    """The service a guide is from, or '' for one of the user's own."""
    return next((key for key, _name, _site, begins in SERVICES if (location or '').startswith(begins)), '')


def guide_country(location):
    """The two letters of the country a service's guide is for, or ''."""
    found = re.search(r'/epg-([a-z]{2})\.xml|/epg_ripper_([A-Z]{2})(?:_[A-Z]+)*\d*\.xml', location or '')
    code = (found.group(1) or found.group(2)).lower() if found else ''
    return 'uk' if code == 'gb' else code


@dataclass(frozen=True)
class GuidePolicy:
    """What the user allows. Sent to the process that reads the guides."""

    services: tuple = ALL_SERVICES
    # Addresses of guides the user removed, and countries not to look at.
    removed: tuple = ()
    countries: tuple = ()

    def allows(self, location):
        service = service_of(location)
        return (not service or service in self.services) and location not in self.removed and guide_country(location) not in self.countries


def clean_policy(raw):
    """As saved in the config: a dict of three lists."""
    raw = raw if isinstance(raw, dict) else {}
    texts = lambda key: list(dict.fromkeys(item for item in raw.get(key) or [] if isinstance(item, str) and item)
                             ) if isinstance(raw.get(key), list) else []
    services = [key for key in texts('services') if key in ALL_SERVICES] if isinstance(raw.get('services'), list) else list(ALL_SERVICES)
    return {'services': services, 'removed': texts('removed')[-MOST_REMOVED:],
            'countries': [code for code in texts('countries') if re.fullmatch('[a-z]{2}', code)]}


def policy_of(config):
    saved = clean_policy(config.get('online_guides'))
    return GuidePolicy(tuple(saved['services']), tuple(saved['removed']), tuple(saved['countries']))


class GuideLog:
    """Lines with their time in a file, which the app shows. An empty path keeps none."""

    def __init__(self, path=''):
        self._path = Path(path) if path else None

    def begin(self):
        """Leave the newer half when the file has grown long."""
        try:
            if self._path is not None and self._path.stat().st_size > MOST_LOG_BYTES:
                text = read_log(self._path, MOST_LOG_BYTES // 2)
                part = self._path.with_suffix('.part')
                # As it is: Windows would add a carriage return to every line.
                part.write_text(text, encoding='utf-8', newline='\n')
                os.replace(part, self._path)
        except OSError:
            pass

    def __call__(self, text):
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._path, 'a', encoding='utf-8', newline='\n') as out:
                out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {text}\n")
        except OSError:
            # A log is no reason to stop.
            pass


def read_log(path, most=200 * 1024):
    """The end of the log, from the start of a line. Blocks."""
    try:
        with open(path, 'rb') as file:
            size = file.seek(0, os.SEEK_END)
            file.seek(max(0, size - most))
            data = file.read()
    except OSError:
        return ''
    if size > most:
        data = data.partition(b'\n')[2]
    # Logs of earlier versions on Windows have one or more at the end of each line.
    return re.sub(r'\r+\n', '\n', data.decode('utf-8', 'replace'))


def remove_leftovers(folder, now=None, older=6 * 3600):
    """Delete what downloads left behind when the app ended meanwhile. Returns the bytes that are free again."""
    now, freed = now or time.time(), 0
    for pattern in ('download-*.part', '*.json.part', 'server-*.xml'):
        for path in Path(folder).glob(pattern):
            try:
                info = path.stat()
                # One under way is written to all the time.
                if now - info.st_mtime > older:
                    path.unlink()
                    freed += info.st_size
            except OSError:
                continue
    return freed
