from tvhplayer.core.languages import (
    LANGUAGES, clean_language, clean_server_language, language_choices, language_codes, language_name,
)
from tvhplayer.core.models import ServerConfig


def test_every_spelling_of_a_language_is_known_once():
    codes = [code for key, (_name, codes) in LANGUAGES.items() for code in (key, *codes)]
    assert len(codes) == len(set(codes))
    names = [name for _code, name in language_choices()]
    assert names == sorted(names)
    assert language_name('ger') == language_name('deu') == language_name('de-AT') == 'German'
    assert language_name('und') == '' and language_name(None) == '' and language_name('xyz') == 'xyz'
    assert language_codes('fr') == ['fra', 'fre', 'fr']
    assert language_codes('') == language_codes('off') == []


def test_saved_choices_are_checked():
    assert clean_language('fr') == 'fr' and clean_language('off') == '' and clean_language(['fr']) == ''
    assert clean_language('off', subtitles=True) == 'off'
    assert clean_server_language(None) is None and clean_server_language('') == '' and clean_server_language('zz') is None
    server = ServerConfig.from_dict({'name': 'tv', 'audio_language': 'fr', 'subtitle_language': 'off'})
    assert ServerConfig.from_dict(server.to_dict()) == server
    assert ServerConfig.from_dict({'name': 'old'}).audio_language is None
