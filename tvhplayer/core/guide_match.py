"""Match the server's channels to channels in programme guides. No Qt imports.

A channel whose guide ID (a playlist's ``tvg-id``) equals a guide channel's
ID gets that guide on its own. Matching by name only makes suggestions,
because names like "FOX" or "BBC One" exist in many regions. The user
confirms a suggestion before it is used. Name clean-up and the "+1" handling
follow Headendarr's matcher (Apache 2.0, Josh Sunnex).
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

# Words that say how a channel is sent, not which channel it is.
_QUALITY_WORDS = {
    'hd', 'fhd', 'uhd', 'sd', 'hq', 'lq', '4k', '8k', 'hevc', 'h264', 'h265',
    '2160p', '1080p', '1080i', '720p', '576p', '576i', '540p', '480p', '360p',
    'backup', 'repuesto', 'raw', 'vip',
}
# iptv-org feeds that differ only in picture quality.
_QUALITY_FEEDS = {'', 'sd', 'hd', 'fhd', 'uhd', '4k'}
# "UK: BBC One", "UK| BBC One", "|UK| BBC One", "[UK] BBC One", "(UK) BBC One", "UK - BBC One".
_REGION_PREFIX = re.compile(r'^\s*(?:EX[-_]YU\s*[:|]|[\[(|]\s*[^\])|]{1,6}\s*[\])|]|[A-Z]{2,4}\s*[:|]|[A-Z]{2}\s+-\s)\s*')
_PLUS_ONE = re.compile(r'(?:\+\s*1|\bplus\s*1)\s*$')
_WORDS = re.compile(r'[^\W_]+')
# Some guides number a country's files: ``CNN.us2``.
_COUNTRY = re.compile(r'\.([a-z]{2})\d?$')

SCORE_ID = 1.0
SCORE_NAME = 0.94
SCORE_NAME_OTHER_FEED = 0.9
FUZZY_CUTOFF = 0.85
FUZZY_CAP = 0.88
COUNTRY_BONUS = 0.03
MAX_SUGGESTIONS = 5
# A "+1" channel shows the same programmes an hour later.
PLUS_ONE_SHIFT = 60


def normalize_id(value: str) -> str:
    """Compare guide IDs without case and without an iptv-org quality feed (``@HD``).

    Other feeds stay: ``HBO.us@West`` or ``Fox.us@WFTXTV`` run another
    schedule than the guide's ``HBO.us`` or ``Fox.us``.
    """
    value = (value or '').strip().casefold()
    base, _sep, feed = value.partition('@')
    return base.strip() if feed.strip() in _QUALITY_FEEDS else value


def id_country(value: str) -> str:
    """The two-letter country ending of an ID like ``BBCOne.uk``, or ''."""
    match = _COUNTRY.search((value or '').strip().casefold().partition('@')[0].strip())
    return match.group(1) if match else ''


def clean_name(name: str) -> Tuple[str, bool]:
    """``(words, plus_one)``: the name without region prefix, quality words and punctuation."""
    text = name or ''
    for _ in range(2):
        stripped = _REGION_PREFIX.sub('', text, count=1)
        if stripped == text or not stripped.strip():
            break
        text = stripped
    # Guides write La Séptima where providers write LA SEPTIMA.
    text = unicodedata.normalize('NFKD', text).casefold().replace('ı', 'i')
    text = ''.join(char for char in text if not unicodedata.combining(char)).replace('&', ' and ')
    plus_one = bool(_PLUS_ONE.search(text))
    if plus_one:
        text = _PLUS_ONE.sub('', text)
    # "Bloomberg TV+" is another channel than "Bloomberg TV".
    text = text.replace('+', ' plus ')
    words = [word for word in _WORDS.findall(text) if word not in _QUALITY_WORDS]
    return ' '.join(words), plus_one


@dataclass(frozen=True)
class GuideChannel:
    """One ``<channel>`` of a guide file."""

    source: str
    id: str
    names: Tuple[str, ...] = ()
    programmes: int = 0
    last_stop: int = 0

    @property
    def name(self) -> str:
        return self.names[0] if self.names else self.id


@dataclass
class ServerChannel:
    uuid: str
    name: str
    number: str = ''
    # The guide IDs of the channel's services (an IPTV mux's EPG ID).
    epg_ids: Tuple[str, ...] = ()
    enabled: bool = True
    # Our guide channels and others the channel takes programmes from.
    epggrab: Tuple[str, ...] = ()
    # The names of the groups the channel is in, which often start with its country.
    groups: Tuple[str, ...] = ()
    # From an antenna, dish or cable, whose broadcast has a guide of its own.
    broadcast: bool = False


@dataclass(frozen=True)
class Suggestion:
    channel: GuideChannel
    score: float
    shift: int = 0
    reason: str = ''
    # The same name, and no sign of another country: safe to tick for the user.
    sure: bool = False


@dataclass(frozen=True)
class Assignment:
    """Where a channel's programmes come from."""

    channel: GuideChannel
    shift: int = 0
    # 'id' when the IDs are equal, 'name' when the names are, 'chosen' when the user picked it.
    how: str = 'id'


@dataclass
class Choice:
    """The user's decision for one channel, saved in tvhplayer.conf.

    An empty ``id`` means the channel gets no guide, even when one has its ID.
    """

    source: str = ''
    id: str = ''
    shift: int = 0

    @classmethod
    def from_dict(cls, data) -> Optional['Choice']:
        if not isinstance(data, dict):
            return None
        try:
            shift = int(data.get('shift') or 0)
        except (TypeError, ValueError):
            shift = 0
        return cls(str(data.get('source') or ''), str(data.get('id') or ''), shift)

    def to_dict(self) -> dict:
        return {'source': self.source, 'id': self.id, 'shift': self.shift}


@dataclass
class GuideIndex:
    """Every channel of the guides in use, looked up by ID and by name."""

    channels: List[GuideChannel] = field(default_factory=list)
    # Sources in the user's order: an ID found in two guides comes from the first.
    order: List[str] = field(default_factory=list)

    def __post_init__(self):
        rank = self._rank = {source: index for index, source in enumerate(self.order)}
        self._by_id: Dict[str, List[GuideChannel]] = {}
        self._by_key: Dict[Tuple[str, str], GuideChannel] = {}
        self._by_name: Dict[str, List[Tuple[GuideChannel, bool]]] = {}
        self._by_word: Dict[str, set] = {}
        # US stations by call sign and network.
        self._stations: Dict[Tuple[str, str], GuideChannel] = {}
        for channel in self.channels:
            self._by_key[(channel.source, channel.id)] = channel
            key = normalize_id(channel.id)
            if key:
                self._by_id.setdefault(key, []).append(channel)
            for name in set(channel.names) or {channel.id}:
                words, plus_one = clean_name(name)
                if not words:
                    continue
                entries = self._by_name.setdefault(words, [])
                if (channel, plus_one) not in entries:
                    entries.append((channel, plus_one))
                for key in _word_keys(words):
                    self._by_word.setdefault(key, set()).add(words)
                if id_country(channel.id) == 'us' and channel.programmes and not plus_one:
                    sign, networks = call_sign(name), _NETWORKS.intersection(words.split())
                    if sign and len(networks) == 1:
                        self._stations.setdefault((sign, *networks), channel)
        for matches in self._by_id.values():
            matches.sort(key=lambda ch: (rank.get(ch.source, len(rank)), -ch.programmes))

    def find(self, source: str, channel_id: str) -> Optional[GuideChannel]:
        return self._by_key.get((source, channel_id))

    def by_id(self, epg_id: str) -> Optional[GuideChannel]:
        matches = self._by_id.get(normalize_id(epg_id))
        return matches[0] if matches else None

    def same_name(self, name: str) -> List[Tuple[GuideChannel, int]]:
        """``(guide channel, shift)`` of those with this name and programmes, in the sources' order."""
        words, plus_one = clean_name(name)
        found = []
        for guide, guide_plus_one in self._by_name.get(words, ()) if words else ():
            if guide.programmes and (plus_one or not guide_plus_one):
                found.append((guide, PLUS_ONE_SHIFT if plus_one != guide_plus_one else 0))
        # A guide of the "+1" channel itself needs no shift; then the first source, then the fullest guide.
        found.sort(key=lambda match: (match[1], self._rank.get(match[0].source, len(self._rank)), -match[0].programmes))
        return found

    def station(self, name: str) -> Optional[GuideChannel]:
        """The US station with the call sign and network in ``name``, however its town is written."""
        sign, networks = call_sign(name), _NETWORKS.intersection(clean_name(name)[0].split())
        return self._stations.get((sign, *networks)) if sign and len(networks) == 1 else None

    def search(self, text: str, limit: int = 50) -> List[GuideChannel]:
        """Guide channels whose ID or name contains ``text``, for picking one by hand."""
        needle = (text or '').casefold().strip()
        if not needle:
            return []
        found = []
        for channel in self.channels:
            if needle in channel.id.casefold() or any(needle in name.casefold() for name in channel.names):
                found.append(channel)
                if len(found) >= limit:
                    break
        return found

    def suggest(self, channel: ServerChannel, region: str = '') -> List[Suggestion]:
        """Guide channels with a name like this channel's, best first."""
        words, plus_one = clean_name(channel.name)
        if not words:
            return []
        countries = {id_country(epg_id) for epg_id in channel.epg_ids} - {''}
        if region and not countries:
            countries.add(region)
        best: Dict[Tuple[str, str], Suggestion] = {}

        def offer(guide: GuideChannel, guide_plus_one: bool, score: float, reason: str):
            shift = 0
            if plus_one != guide_plus_one:
                if not plus_one:
                    return  # A "+1" guide never fits the channel itself.
                score -= SCORE_NAME - SCORE_NAME_OTHER_FEED
                shift = PLUS_ONE_SHIFT
            country = id_country(guide.id)
            foreign = bool(country and countries and country not in countries)
            if country and countries:
                score += -COUNTRY_BONUS if foreign else COUNTRY_BONUS
            key = (guide.source, guide.id)
            if key not in best or best[key].score < score:
                best[key] = Suggestion(guide, round(score, 4), shift, reason, reason == 'name' and not foreign)

        for guide, guide_plus_one in self._by_name.get(words, ()):
            offer(guide, guide_plus_one, SCORE_NAME, 'name')
        candidates = set()
        for key in _word_keys(words):
            candidates |= self._by_word.get(key, set())
        candidates.discard(words)
        matcher = SequenceMatcher(None, '', words)
        for other in candidates:
            matcher.set_seq1(other)
            if matcher.real_quick_ratio() < FUZZY_CUTOFF or matcher.quick_ratio() < FUZZY_CUTOFF:
                continue
            ratio = matcher.ratio()
            if ratio < FUZZY_CUTOFF:
                continue
            for guide, guide_plus_one in self._by_name[other]:
                offer(guide, guide_plus_one, min(ratio, FUZZY_CAP), 'similar name')
        ranked = sorted(best.values(), key=lambda s: (-s.score, s.channel.name.casefold(), s.channel.id))
        return ranked[:MAX_SUGGESTIONS]


def _word_keys(words: str) -> set:
    """Keys of names worth comparing: a shared word, or a word's first four letters."""
    keys = set()
    for word in words.split():
        if len(word) > 1:
            keys.add(word)
        if len(word) >= 4:
            keys.add('^' + word[:4])
    return keys


def main_region(channels: Iterable[ServerChannel]) -> str:
    """The country most of the channels' guide IDs end in, to break ties between names."""
    counts = Counter(id_country(epg_id) for channel in channels for epg_id in channel.epg_ids)
    counts.pop('', None)
    return counts.most_common(1)[0][0] if counts else ''


# Names providers write in front of a group or channel, besides the two-letter codes.
_COUNTRY_NAMES = {
    'gb': 'uk', 'usa': 'us', 'england': 'uk', 'britain': 'uk', 'united kingdom': 'uk', 'united states': 'us',
    'america': 'us', 'france': 'fr', 'germany': 'de', 'deutschland': 'de', 'ger': 'de', 'austria': 'at',
    'switzerland': 'ch', 'netherlands': 'nl', 'nederland': 'nl', 'belgium': 'be', 'italy': 'it', 'italia': 'it',
    'spain': 'es', 'españa': 'es', 'portugal': 'pt', 'poland': 'pl', 'polska': 'pl', 'turkey': 'tr', 'türkiye': 'tr',
    'greece': 'gr', 'romania': 'ro', 'sweden': 'se', 'norway': 'no', 'denmark': 'dk', 'finland': 'fi',
    # Three letters, as in sports or as ISO has them.
    'mex': 'mx', 'arg': 'ar', 'srb': 'rs', 'cro': 'hr', 'hrv': 'hr', 'swe': 'se', 'sws': 'ch', 'sui': 'ch', 'che': 'ch',
    'rus': 'ru', 'saf': 'za', 'rsa': 'za', 'zaf': 'za', 'ukr': 'ua', 'uru': 'uy', 'ury': 'uy', 'bra': 'br', 'bih': 'ba',
    'por': 'pt', 'prt': 'pt', 'esp': 'es', 'fra': 'fr', 'ita': 'it', 'pol': 'pl', 'tur': 'tr', 'gre': 'gr', 'grc': 'gr',
    'nor': 'no', 'den': 'dk', 'dnk': 'dk', 'fin': 'fi', 'hun': 'hu', 'cze': 'cz', 'svk': 'sk', 'svn': 'si', 'bul': 'bg',
    'bgr': 'bg', 'rou': 'ro', 'chl': 'cl', 'col': 'co', 'per': 'pe', 'ned': 'nl', 'nld': 'nl', 'bel': 'be', 'aut': 'at',
    'deu': 'de', 'aus': 'au', 'can': 'ca', 'irl': 'ie', 'isr': 'il', 'jpn': 'jp', 'kor': 'kr', 'alb': 'al', 'mkd': 'mk',
    'canada': 'ca', 'australia': 'au', 'india': 'in', 'ind': 'in', 'ireland': 'ie', 'brazil': 'br', 'brasil': 'br',
}
# Codes that are mostly something else in front of a name.
_NOT_COUNTRIES = {'tv', 'hd', 'sd', 'my', 'to', 'ex'}
# Each station has one of its own. Names have them in capitals.
_CALL_SIGN = re.compile(r'\b([KW][A-Z]{2,3})\b(?:-(?:TV|DT|LD|CD))?')
_NOT_SIGNS = frozenset('WEST WAR WARS WEB WILD WIN WINE WINGS WOLF WOOD WORK WOW KEY KID KIDS KICK KING KISS'.split())
_NETWORKS = frozenset({'abc', 'cbs', 'nbc', 'fox', 'cw', 'pbs', 'mytv', 'telemundo', 'univision'})
_FIRST_WORDS = re.compile(r'[^\W\d_]+(?: [^\W\d_]+)?')


def named_country(text: str) -> str:
    """The country a group or channel name starts with, as in ``UK ✨ SPORT``, or an empty string."""
    match = _FIRST_WORDS.search(text or '')
    if match is None:
        return ''
    words = match.group()
    first = words.split(' ', 1)[0]
    for name in (words, first):
        country = _COUNTRY_NAMES.get(name.casefold())
        if country:
            return country
    # "IT" is Italy and "It" is a word.
    code = first.casefold()
    return code if len(first) == 2 and first.isascii() and first.isupper() and code not in _NOT_COUNTRIES else ''


def channel_country(channel: ServerChannel) -> str:
    """The one country the channel's name, or else its groups, name; empty when none or several."""
    prefix = _REGION_PREFIX.match(channel.name)
    own = named_country(prefix.group()) if prefix else ''
    if own == 'ar' and any((group or '').casefold().startswith('arab') for group in channel.groups):
        # AR is Argentina, and what providers write in front of Arabic channels.
        return ''
    countries = {own} if own else {named_country(group) for group in channel.groups} - {''}
    return countries.pop() if len(countries) == 1 else ''


def call_sign(name: str) -> str:
    """The call sign of a US station in its name, such as WPBF, or ''."""
    signs = set(_CALL_SIGN.findall(name or '')) - _NOT_SIGNS
    return signs.pop().casefold() if len(signs) == 1 else ''


def name_match(channel: ServerChannel, index: GuideIndex) -> Optional[Assignment]:
    """The guide channel with this channel's name in its country, or None when no country is named.

    A name alone says little: FOX is in many countries, with other programmes in each.
    """
    region = '' if channel.broadcast else channel_country(channel)
    if not region:
        return None
    for guide, shift in index.same_name(channel.name):
        if id_country(guide.id) == region:
            return Assignment(guide, shift, 'name')
    if region == 'us':
        guide = index.station(channel.name)
        if guide is not None:
            return Assignment(guide, 0, 'name')
    return None


def assign(
    channels: Sequence[ServerChannel],
    index: GuideIndex,
    choices: Dict[str, Choice],
) -> Dict[str, Assignment]:
    """Each channel's guide: the user's choice, else the one with its ID, else with its name in its country."""
    result = {}
    for channel in channels:
        choice = choices.get(channel.uuid)
        if choice is not None:
            if not choice.id:
                continue
            guide = index.find(choice.source, choice.id)
            if guide is not None:
                result[channel.uuid] = Assignment(guide, choice.shift, 'chosen')
                continue
            # The chosen guide was removed: fall back to the channel's ID.
        same = next((guide for guide in map(index.by_id, channel.epg_ids) if guide is not None), None)
        found = Assignment(same) if same is not None else None
        if found is None or not same.programmes:
            found = name_match(channel, index) or found
        if found is not None:
            result[channel.uuid] = found
    return result
