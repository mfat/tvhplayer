import pytest

from tvhplayer.core.source_session import SourceInfo, SourceSession, Stream
from tvhplayer.core.sources import SourceProvider, SourceRegistry


class Session(SourceSession):
    def load(self, progress=None):
        raise NotImplementedError

    def resolve(self, channel, profile=None):
        return Stream('https://x.invalid')


class Radio(SourceProvider):
    def __init__(self, name='radio', entries=()):
        self.id, self.saved, self.opened = name, list(entries), []

    def entries(self):
        return self.saved

    def info(self, entry):
        return SourceInfo(f"{self.id}:{entry['id']}", entry['name'])

    def open(self, entry, refresh=False, last_key=None):
        self.opened.append((entry['name'], refresh, last_key))
        return Session()


def test_sources_are_listed_by_provider_and_found_by_key():
    registry = SourceRegistry()
    first, second = Radio('a', [{'id': 1, 'name': 'One'}]), Radio('b', [{'id': 1, 'name': 'One'}])
    registry.register(first)
    registry.register(second)
    assert [source.key for source in registry.all()] == ['a:1', 'b:1']
    registry.find('b:1').open(refresh=True, last_key='x')
    assert (first.opened, second.opened) == ([], [('One', True, 'x')])
    second.saved.clear()
    assert registry.find('b:1') is None and registry.find('') is None and registry.find(None) is None


def test_a_provider_is_registered_once():
    registry = SourceRegistry()
    registry.register(Radio())
    for bad in (Radio(), Radio('')):
        with pytest.raises(ValueError):
            registry.register(bad)


def test_work_under_way_keeps_the_source_as_it_was():
    entry = {'id': 1, 'name': 'One', 'password': 'secret'}
    registry, radio = SourceRegistry(), Radio(entries=[entry])
    registry.register(radio)
    source = registry.find('radio:1').apart()
    entry['name'] = 'Renamed'
    source.open()
    assert radio.opened == [('One', False, None)]
    assert 'secret' not in repr(source)
