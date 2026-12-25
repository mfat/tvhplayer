import gzip
import http.server
import lzma
import threading
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tvhplayer.core.guide_feeds import (
    IPTV_EPG_FILE,
    NO_PROGRAMMES,
    NOT_A_GUIDE,
    SHRANK,
    GuideCache,
    GuideError,
    GuideSource,
    GuideSummary,
    build_index,
    channels_in_list,
    epgshare_files,
    find_guides,
    format_time,
    guide_name,
    parse_time,
    summarize,
    write_server_guide,
)
from tvhplayer.core.guide_match import Assignment, GuideChannel, ServerChannel

NOW = 1_800_000_000  # 2027-01-15 08:00:00 UTC


def _xmltv(programmes, channels=(('BBCOne.uk', 'BBC One'), ('Dave.uk', 'Dave'))):
    parts = ['<?xml version="1.0" encoding="UTF-8"?>\n<tv>']
    for channel_id, name in channels:
        parts.append(f'<channel id="{channel_id}"><display-name>{name}</display-name></channel>')
    for channel_id, start, stop, title in programmes:
        parts.append(
            f'<programme start="{format_time(start)}" stop="{format_time(stop)}" channel="{channel_id}">'
            f'<title lang="en">{title}</title><desc>About &amp; more</desc></programme>'
        )
    parts.append('</tv>\n')
    return '\n'.join(parts).encode('utf-8')


def _day(channel_id='BBCOne.uk', hours=24, start=NOW):
    return [(channel_id, start + h * 3600, start + (h + 1) * 3600, f'Show {h}') for h in range(hours)]


def test_times_with_and_without_zone():
    assert parse_time('20270115080000 +0000') == (NOW, True)
    assert parse_time('20270115090000 +0100') == (NOW, True)
    assert parse_time('20270115033000 -04:30') == (NOW, True)
    assert parse_time('20270115080000') == (NOW, False)
    assert parse_time('202701150800 Z') == (NOW, True)
    assert parse_time('rubbish') == (None, False)
    assert format_time(NOW) == '20270115080000 +0000'


def test_summary_reads_gzip_and_xz(tmp_path):
    data = _xmltv(_day() + _day('Dave.uk', 2))
    for name, packed in (('g.xml', data), ('g.xml.gz', gzip.compress(data)), ('g.xml.xz', lzma.compress(data))):
        (tmp_path / name).write_bytes(packed)
        summary = summarize(str(tmp_path / name))
        assert summary.programmes == 26
        assert summary.channels['BBCOne.uk'] == {'names': ['BBC One'], 'programmes': 24, 'last': NOW + 24 * 3600}
        assert summary.no_zone == 0


def test_summary_rejects_what_is_not_a_guide(tmp_path):
    for text in ('<html><body>Not found</body></html>', 'not xml at all', ''):
        path = tmp_path / 'bad.xml'
        path.write_text(text)
        with pytest.raises(GuideError) as info:
            summarize(str(path))
        assert str(info.value) == NOT_A_GUIDE


def test_source_settings_round_trip_and_due():
    source = GuideSource.from_dict({'location': ' https://x/g.xml ', 'server': 'builtin', 'hours': 0})
    assert source.location == 'https://x/g.xml'
    assert source.hours == 0
    assert GuideSource.from_dict(source.to_dict()) == source
    assert GuideSource.from_dict({'hours': 'x'}).hours == 12
    assert GuideSource.from_dict(None).location == ''
    fresh = GuideSource('https://x', 'builtin')
    assert fresh.is_due(NOW)
    fresh.tried = NOW - 60
    assert not fresh.is_due(NOW)  # failed a minute ago
    fresh.updated = fresh.tried = NOW - 13 * 3600
    assert fresh.is_due(NOW)
    fresh.hours = 0
    assert not fresh.is_due(NOW)


def test_names():
    assert guide_name('https://iptv-epg.org/files/epg-gb.xml.gz') == 'iptv-epg.org: epg-gb'
    assert guide_name('/home/me/guide.xml') == 'guide.xml'


@pytest.fixture
def web(tmp_path):
    folder = tmp_path / 'web'
    folder.mkdir()

    class Files(http.server.BaseHTTPRequestHandler):
        # Each file is read whole and closed before the answer: the stock
        # handler could still hold it open when a test changed it, which
        # Windows does not allow.
        def do_GET(self):
            try:
                data = (folder / self.path.lstrip('/')).read_bytes()
            except OSError:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Files)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield folder, f'http://127.0.0.1:{server.server_address[1]}'
    server.shutdown()


def test_cache_keeps_the_last_good_copy(web, tmp_path):
    folder, base = web
    cache = GuideCache(tmp_path / 'cache')
    url = f'{base}/guide.xml.gz'
    (folder / 'guide.xml.gz').write_bytes(gzip.compress(_xmltv(_day(hours=48))))
    assert cache.refresh(url).programmes == 48
    good = Path(cache.file(url)).read_bytes()

    (folder / 'guide.xml.gz').write_bytes(gzip.compress(_xmltv(_day(hours=10))))
    with pytest.raises(GuideError) as info:
        cache.refresh(url)
    assert str(info.value) == SHRANK
    (folder / 'guide.xml.gz').write_bytes(_xmltv([]))
    with pytest.raises(GuideError) as info:
        cache.refresh(url)
    assert str(info.value) == NO_PROGRAMMES
    (folder / 'guide.xml.gz').unlink()
    with pytest.raises(GuideError):
        cache.refresh(url)
    assert open(cache.file(url), 'rb').read() == good
    assert cache.summary(url).programmes == 48
    assert [p.name for p in (tmp_path / 'cache').iterdir() if p.suffix == '.part'] == []

    (folder / 'guide.xml.gz').write_bytes(gzip.compress(_xmltv(_day(hours=30))))
    assert cache.refresh(url).programmes == 30


def test_cache_copies_local_files(tmp_path):
    cache = GuideCache(tmp_path / 'cache')
    path = tmp_path / 'mine.xml'
    path.write_bytes(_xmltv(_day(hours=5)))
    assert cache.refresh(str(path)).programmes == 5
    path.write_text('broken')
    with pytest.raises(GuideError):
        cache.refresh(str(path))
    assert cache.summary(str(path)).programmes == 5
    path.unlink()
    with pytest.raises(GuideError):
        cache.refresh(str(path))
    cache.forget(str(path))
    assert cache.summary(str(path)) is None


def _built(tmp_path, assignments, names=None):
    cache = GuideCache(tmp_path / 'cache')
    source = tmp_path / 'g.xml'
    source.write_bytes(_xmltv(_day(hours=3, start=NOW - 3600) + _day('Dave.uk', 2)))
    cache.refresh(str(source))
    index = build_index(cache, [GuideSource(str(source), 'builtin')])
    resolved = {uuid: Assignment(index.find(str(source), guide_id), shift) for uuid, (guide_id, shift) in assignments.items()}
    result = write_server_guide(cache, resolved, names or {}, tmp_path / 'out', now=NOW)
    return result, ET.parse(result.path).getroot()


def test_server_guide_has_one_channel_per_tv_channel(tmp_path):
    result, root = _built(tmp_path, {'u1': ('BBCOne.uk', 0), 'u2': ('BBCOne.uk', 60), 'u3': ('Dave.uk', 0)},
                          {'u1': 'BBC One', 'u2': 'BBC One +1 & Co'})
    assert [c.get('id') for c in root.findall('channel')] == ['tvhplayer.u1', 'tvhplayer.u2', 'tvhplayer.u3']
    assert root.find('channel/display-name').text == 'BBC One (TVHplayer guide)'
    assert root.findall('channel/display-name')[1].text == 'BBC One +1 & Co (TVHplayer guide)'
    starts = {}
    for programme in root.findall('programme'):
        starts.setdefault(programme.get('channel'), []).append(programme.get('start'))
        assert programme.find('desc').text == 'About & more'
    # The programme that ended at NOW is left out; the +1 copy of it still runs.
    assert starts['tvhplayer.u1'] == [format_time(NOW), format_time(NOW + 3600)]
    assert starts['tvhplayer.u2'] == [format_time(NOW), format_time(NOW + 3600), format_time(NOW + 7200)]
    assert result.programmes == {'u1': 2, 'u2': 3, 'u3': 2}
    assert result.last_stop['u2'] == NOW + 3 * 3600


def test_server_guide_without_assignments_is_empty(tmp_path):
    result, root = _built(tmp_path, {})
    assert root.tag == 'tv' and list(root) == []
    assert result.programmes == {}


def test_epgshare_lists():
    html = ''.join(f'<a href="epg_ripper_{n}.xml.gz">epg_ripper_{n}.xml.gz</a>'
                   for n in ('UK1', 'US2', 'US_LOCALS1', 'USA1', 'DE1', 'ALL_SOURCES1'))
    assert epgshare_files(html, ['uk']) == ['UK1']
    assert epgshare_files(html, ['us', 'de']) == ['US2', 'US_LOCALS1', 'DE1']
    text = '202610260537\n\n\n-- epg_ripper_UK1 --\n\n4seven.uk\nBBC.One.HD.uk\n'
    assert [(c.id, c.names) for c in channels_in_list(text, 'x')] == [
        ('4seven.uk', ('4seven',)), ('BBC.One.HD.uk', ('BBC One HD',))]


def test_find_guides_ranks_and_recommends():
    channels = [ServerChannel(f'c{n}', '', epg_ids=(f'C{n}.uk',)) for n in range(10)]
    channels.append(ServerChannel('x', '', epg_ids=('X.de',)))
    index = '<a>epg_ripper_UK1.xml.gz</a><a>epg_ripper_DE1.xml.gz</a>'
    lists = {
        'epg_ripper_UK1.txt': '\n'.join(f'C{n}.uk' for n in range(3)),
        'epg_ripper_DE1.txt': 'Other.de',
    }

    def fetch_text(url):
        if url.endswith('/'):
            return index
        return lists[url.rsplit('/', 1)[-1]]

    def fetch_summary(url):
        if url == IPTV_EPG_FILE.format(code='gb'):
            return GuideSummary({f'c{n}.uk': {'programmes': 1} for n in range(9)})
        raise GuideError('Could not download the guide.')

    seen = []
    candidates, problems = find_guides(channels, fetch_text, fetch_summary, status=seen.append)
    assert [(c.name, c.matched, c.total, c.recommended) for c in candidates] == [
        ('iptv-epg.org GB', 9, 11, True),
        ('epgshare01 UK1', 3, 11, False),
    ]
    assert problems == []
    assert seen[0] == 'Looking for TV guides…'


def test_find_guides_reports_unreachable_sites():
    def broken(_url):
        raise OSError('down')

    candidates, problems = find_guides(
        [ServerChannel('a', '', epg_ids=('A.uk',))], broken, lambda url: GuideSummary({'a.uk': {'programmes': 1}}))
    assert [c.name for c in candidates] == ['iptv-epg.org GB']
    assert problems == ['epgshare01 could not be reached.']
    assert find_guides([ServerChannel('a', 'No country')], broken, broken) == ([], [])


def test_guides_are_found_by_name_in_the_channels_country():
    channels = [ServerChannel('1', 'BBC ONE FHD', groups=('UK ✨ ENGLAND',)), ServerChannel('2', 'UK: Dave'),
                ServerChannel('3', 'FOX')]

    def fetch_text(url):
        if url.endswith('/'):
            return '<a>epg_ripper_UK1.xml.gz</a><a>epg_ripper_US2.xml.gz</a>'
        assert 'US2' not in url
        return 'BBC.One.HD.uk\nFOX.uk'

    def fetch_summary(url):
        return GuideSummary({'Dave.uk': {'names': ['UK - Dave'], 'programmes': 3},
                             'BBCOne.uk': {'names': ['UK - BBC One'], 'programmes': 0}})

    candidates, problems = find_guides(channels, fetch_text, fetch_summary)
    assert {c.name: c.matched for c in candidates} == {'epgshare01 UK1': 1, 'iptv-epg.org GB': 1} and not problems
    known = [c.location for c in candidates]
    assert find_guides(channels, fetch_text, fetch_summary, known=known) == ([], [])


def test_index_uses_good_copies_only(tmp_path):
    cache = GuideCache(tmp_path / 'cache')
    good = tmp_path / 'good.xml'
    good.write_bytes(_xmltv(_day(hours=2)))
    cache.refresh(str(good))
    index = build_index(cache, [GuideSource('https://never.loaded/x.xml', 'builtin'), GuideSource(str(good), 'builtin')])
    assert index.order == [str(good)]
    assert index.find(str(good), 'BBCOne.uk') == GuideChannel(str(good), 'BBCOne.uk', ('BBC One',), 2, NOW + 7200)


def test_fast_reading_finds_what_full_parsing_finds(tmp_path, monkeypatch):
    import tvhplayer.core.guide_feeds as feeds

    text = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<tv>'
        '<channel id="A&amp;B.uk"><display-name>A</display-name></channel>'
        '<programmeX channel="A&amp;B.uk"/>'
        + ''.join(
            f'<programme start="{format_time(NOW + h * 60)}" channel="A&amp;B.uk"><title>Ä {h} &lt;1&gt;</title></programme>\n'
            f"<programme start='{format_time(NOW + h * 60)}' channel='Other.uk'><title>x</title></programme>"
            for h in range(40)
        )
        + f'<programme start="{format_time(NOW)}" channel="A&amp;B.uk" />'
        + '<programme start="20270101000000" channel="A&amp;B.uk"><title>&nbsp;</title></programme>'
        + '</tv>'
    )
    path = tmp_path / 'g.xml.gz'
    path.write_bytes(gzip.compress(text.encode('utf-8')))
    monkeypatch.setattr(feeds, '_CHUNK', 97)
    found = list(feeds.wanted_programmes(str(path), {'A&B.uk'}))
    titles = [el.findtext('title') for el in found]
    assert titles == [f'Ä {h} <1>' for h in range(40)] + [None]
    assert {el.get('channel') for el in found} == {'A&B.uk'}

    latin = tmp_path / 'latin.xml'
    latin.write_bytes(text.replace('UTF-8', 'ISO-8859-1').replace('<title>&nbsp;</title>', '').encode('latin-1'))
    found = list(feeds.wanted_programmes(str(latin), {'A&B.uk'}))
    assert [el.findtext('title') for el in found][:2] == ['Ä 0 <1>', 'Ä 1 <1>']


@pytest.mark.parametrize('pack', ['plain', 'gzip', 'xz'])
def test_a_read_guide_file_is_closed(tmp_path, pack):
    # The file under an unpacked guide stayed open, so Windows could not
    # replace the cached copy and a compressed guide never refreshed.
    import gc
    import gzip
    import lzma

    import psutil

    from tvhplayer.core.guide_feeds import open_guide

    data = b'<tv></tv>'
    path = tmp_path / 'guide.xml'
    path.write_bytes({'plain': data, 'gzip': gzip.compress(data), 'xz': lzma.compress(data)}[pack])
    gc.disable()
    try:
        with open_guide(str(path)) as handle:
            assert handle.read() == data
        assert str(path) not in [item.path for item in psutil.Process().open_files()]
    finally:
        gc.enable()


def _of(country, count, start=0):
    from tvhplayer.core.guide_match import ServerChannel
    return [ServerChannel(f'{country}{n}', f'{country}: Channel {country} {n}') for n in range(start, start + count)]


def test_countries_that_were_looked_at_leave_their_place_to_others():
    """The biggest four kept theirs, so that no smaller country was ever looked at."""
    from tvhplayer.core.guide_feeds import guide_countries
    codes = [f'{a}{b}' for a in 'BC' for b in 'EFGHIJKLMN']
    channels = [channel for size, code in enumerate(codes) for channel in _of(code, 60 - size)]
    first = guide_countries(channels, 12)
    assert first == [code.lower() for code in codes[:12]]
    assert guide_countries(channels, 12, first) == [code.lower() for code in codes[12:]]
    assert len(guide_countries(channels)) == 20
    assert guide_countries(channels, skip=[code.lower() for code in codes]) == []


def test_a_small_countrys_guide_is_taken_in_a_long_list():
    """It had to cover a fiftieth of all channels, which is more than the country has."""
    from tvhplayer.core.guide_feeds import Candidate, recommend
    spain, few = Candidate('ES', 'es', 149, 9045), Candidate('XX', 'xx', 4, 9045)
    recommend([spain, few], 9045, {'es': set(range(149)), 'xx': set(range(200, 204))})
    assert spain.recommended and not few.recommended
    # As before where the list is short.
    one = Candidate('One', 'one', 1, 40)
    recommend([one], 40, {'one': {1}})
    assert one.recommended


def test_a_spanish_backup_is_the_same_channel():
    from tvhplayer.core.guide_match import clean_name
    assert clean_name('ES: (FHD REPUESTO) DAZN LALIGA') == clean_name('ES: DAZN LALIGA') == ('dazn laliga', False)
