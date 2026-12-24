"""Sources share a guide only when it is the same one, and reading it again mixes nothing up."""

import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

from tests.test_epg import HOUR, NOW, programme
from tvhplayer.core import epg
from tvhplayer.core.epg import Epg


@pytest.fixture
def guides(tmp_path, monkeypatch):
    """Sources whose guides come from one address, which answers by the headers it gets."""
    monkeypatch.setattr(epg, 'run_process',
                        lambda task, args, cancelled, progress, _failed: task(*args, cancelled, progress))
    monkeypatch.setattr(epg, '_download', lambda _location, out, _progress, _cancelled, session: out.write(
        f'<tv>{programme("test", NOW, NOW + HOUR, session.headers.get("X-Region", "Public"))}</tv>'.encode()))
    return Epg(tmp_path / 'epg.sqlite3')


ADDRESS = 'https://t.invalid/guide.xml'


def on_now(guide):
    channel = SimpleNamespace(uuid='s-aa', name='Test', raw={'tvg-id': 'test'})
    return [event.title for event in guide.events(guide.wanted([channel]), NOW, NOW + HOUR)]


@pytest.mark.parametrize('order', [('East', 'West'), ('West', 'East')])
def test_accounts_with_one_guide_address_keep_their_own(guides, order):
    sources = {name: guides.source(name) for name in order}
    for name in (*order, order[0]):
        sources[name].refresh(ADDRESS, {'X-Region': name}, now=NOW)
    assert {name: on_now(guide) for name, guide in sources.items()} == {name: [name] for name in order}
    sources[order[0]].erase()
    assert on_now(sources[order[0]]) == [] and on_now(sources[order[1]]) == [order[1]]


def test_a_public_guide_is_still_shared_and_the_login_not_written(guides):
    first, second, private = (guides.source(name) for name in ('first', 'second', 'private'))
    first.refresh(ADDRESS, now=NOW)
    second.refresh(ADDRESS, {}, now=NOW)
    private.refresh(ADDRESS, {'X-Region': 'hunter2-region', 'Cookie': 'hunter2'}, now=NOW)
    with closing(sqlite3.connect(guides.path)) as db:
        assert db.execute('SELECT count(*) FROM feed').fetchone() == (2,)
        assert not [row for row in db.execute('SELECT * FROM feed') if 'hunter2' in repr(row)]
    assert on_now(first) == on_now(second) == ['Public']


def test_a_guide_is_old_when_what_it_is_asked_with_changed(guides):
    guide = guides.source('one')
    assert not guide.is_fresh(ADDRESS, {}, NOW)
    guide.refresh(ADDRESS, {'X-Region': 'East'}, now=NOW)
    assert guide.is_fresh(ADDRESS, {'X-Region': 'East'}, NOW + 60)
    assert not guide.is_fresh(ADDRESS, {'X-Region': 'West'}, NOW + 60)
    assert not guide.is_fresh(ADDRESS, {}, NOW + 60)
    assert not guide.is_fresh(ADDRESS + '?', {'X-Region': 'East'}, NOW + 60)
    assert not guide.is_fresh(ADDRESS, {'X-Region': 'East'}, NOW + epg.GUIDE_SECONDS)


def test_a_refresh_does_not_swap_the_programmes_of_an_open_view(tmp_path, monkeypatch):
    monkeypatch.setattr(epg, 'run_process',
                        lambda task, args, cancelled, progress, _failed: task(*args, cancelled, progress))
    book, path = Epg(tmp_path / 'epg.sqlite3'), tmp_path / 'guide.xml'
    items = [programme('news', NOW, NOW + HOUR, 'Report'), programme('sports', NOW, NOW + HOUR, 'Football')]
    channels = [SimpleNamespace(uuid=f's-{n}{n}', name=name, raw={'tvg-id': name.lower()})
                for n, name in enumerate(('News', 'Sports'))]
    guide, other = book.source('one'), book.source('other')
    path.write_text(f'<tv>{"".join(items)}</tv>')
    guide.refresh(str(path), now=NOW)
    wanted = guide.wanted(channels)
    path.write_text(f'<tv>{"".join(reversed(items))}</tv>')
    # Another source that has the same guide reads it again.
    other.refresh(str(path), now=NOW)
    right = {'News': 'Report', 'Sports': 'Football'}
    looked = []
    resolve = guide._resolve
    monkeypatch.setattr(guide, '_resolve', lambda *args: looked.append(1) or resolve(*args))
    assert {e.channel_name: e.title for e in guide.events(wanted, NOW, NOW + HOUR)} == right
    assert [e.channel_name for e in guide.search(wanted, 'report', NOW)] == ['News']
    found = guide.now_next(wanted, NOW)
    assert {channel.name: found[channel.uuid].now.title for channel in channels} == right
    # The stations are looked up again once for each time a guide was read, not for each question.
    assert len(looked) == 1
