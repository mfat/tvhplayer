"""Languages of sound and subtitle tracks. No Qt imports.

Broadcasts name a language by a three-letter code, which for some languages has
two spellings (ger and deu), and files often by a two-letter one. mpv compares
codes as text, so it is given every spelling.
"""

from __future__ import annotations

from typing import List, Optional

# Kept in the settings: the track is left to the player, or subtitles stay off.
LANGUAGE_AUTO = ''
SUBTITLES_OFF = 'off'

# Two-letter code -> (name, three-letter codes).
LANGUAGES = {
    'sq': ('Albanian', ('sqi', 'alb')),
    'ar': ('Arabic', ('ara',)),
    'hy': ('Armenian', ('hye', 'arm')),
    'az': ('Azerbaijani', ('aze',)),
    'eu': ('Basque', ('eus', 'baq')),
    'bn': ('Bengali', ('ben',)),
    'bs': ('Bosnian', ('bos',)),
    'bg': ('Bulgarian', ('bul',)),
    'ca': ('Catalan', ('cat',)),
    'zh': ('Chinese', ('zho', 'chi')),
    'hr': ('Croatian', ('hrv', 'scr')),
    'cs': ('Czech', ('ces', 'cze')),
    'da': ('Danish', ('dan',)),
    'nl': ('Dutch', ('nld', 'dut')),
    'en': ('English', ('eng',)),
    'et': ('Estonian', ('est',)),
    'fi': ('Finnish', ('fin',)),
    'fr': ('French', ('fra', 'fre')),
    'gd': ('Gaelic', ('gla',)),
    'gl': ('Galician', ('glg',)),
    'ka': ('Georgian', ('kat', 'geo')),
    'de': ('German', ('deu', 'ger')),
    'el': ('Greek', ('ell', 'gre')),
    'he': ('Hebrew', ('heb',)),
    'hi': ('Hindi', ('hin',)),
    'hu': ('Hungarian', ('hun',)),
    'is': ('Icelandic', ('isl', 'ice')),
    'id': ('Indonesian', ('ind',)),
    'ga': ('Irish', ('gle',)),
    'it': ('Italian', ('ita',)),
    'ja': ('Japanese', ('jpn',)),
    'ko': ('Korean', ('kor',)),
    'ku': ('Kurdish', ('kur',)),
    'lv': ('Latvian', ('lav',)),
    'lt': ('Lithuanian', ('lit',)),
    'mk': ('Macedonian', ('mkd', 'mac')),
    'ms': ('Malay', ('msa', 'may')),
    'mt': ('Maltese', ('mlt',)),
    'no': ('Norwegian', ('nor', 'nob', 'nno')),
    'fa': ('Persian', ('fas', 'per')),
    'pl': ('Polish', ('pol',)),
    'pt': ('Portuguese', ('por',)),
    'ro': ('Romanian', ('ron', 'rum')),
    'ru': ('Russian', ('rus',)),
    'sr': ('Serbian', ('srp', 'scc')),
    'sk': ('Slovak', ('slk', 'slo')),
    'sl': ('Slovenian', ('slv',)),
    'es': ('Spanish', ('spa', 'esl')),
    'sv': ('Swedish', ('swe',)),
    'ta': ('Tamil', ('tam',)),
    'th': ('Thai', ('tha',)),
    'tr': ('Turkish', ('tur',)),
    'uk': ('Ukrainian', ('ukr',)),
    'ur': ('Urdu', ('urd',)),
    'vi': ('Vietnamese', ('vie',)),
    'cy': ('Welsh', ('cym', 'wel')),
}
_NAMES = {code: name for key, (name, codes) in LANGUAGES.items() for code in (key, *codes)}
# Codes that say there is no one language.
_NAMES.update({'mul': 'Several languages', 'qaa': 'Original', 'mis': '', 'und': '', 'zxx': '', 'nar': 'Audio description'})


def language_choices():
    """``(code, name)`` of every language, by name."""
    return [(code, name) for code, (name, _codes) in LANGUAGES.items()]


def language_codes(language: str) -> List[str]:
    """Every spelling of a chosen language, for mpv; none when none is chosen."""
    if language not in LANGUAGES:
        return []
    return [*LANGUAGES[language][1], language]


def language_name(code) -> str:
    """'ger' -> 'German'. A code not known stays as it is; '' when it names no language."""
    code = str(code or '').strip()
    base = code.replace('_', '-').split('-')[0].lower()
    return _NAMES.get(base, code)


def clean_language(value, subtitles=False) -> str:
    """A saved choice, or LANGUAGE_AUTO when it is not one."""
    if isinstance(value, str) and (value in LANGUAGES or (subtitles and value == SUBTITLES_OFF)):
        return value
    return LANGUAGE_AUTO


def clean_server_language(value, subtitles=False) -> Optional[str]:
    """A server's own saved choice; None follows the choice for all servers."""
    if value is None:
        return None
    cleaned = clean_language(value, subtitles)
    return cleaned if cleaned == value else None
