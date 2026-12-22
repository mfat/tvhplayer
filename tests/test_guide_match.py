import pytest

from tvhplayer.core.guide_match import (
    PLUS_ONE_SHIFT,
    Choice,
    GuideChannel,
    GuideIndex,
    ServerChannel,
    assign,
    clean_name,
    id_country,
    main_region,
    named_country,
    normalize_id,
)


def test_ids_compare_without_case_or_feed():
    assert normalize_id(' BBCOne.uk@HD ') == 'bbcone.uk'
    assert normalize_id('BBC.One.HD.uk') == 'bbc.one.hd.uk'
    assert id_country('BBCOne.uk@SD') == 'uk'
    assert id_country('Fox.us@WFTXTV') == 'us'
    # A regional feed has a schedule of its own.
    assert normalize_id('HBO.us@West') == 'hbo.us@west'
    assert normalize_id('Fox.us@WFTXTV') != normalize_id('Fox.us')
    assert id_country('Das Erste') == ''


def test_names_lose_region_quality_and_plus_one():
    assert clean_name('UK: BBC One HD') == ('bbc one', False)
    assert clean_name('|UK| E4 +1') == ('e4', True)
    assert clean_name('[DE] Das Erste FHD') == ('das erste', False)
    assert clean_name('5USA+1') == ('5usa', True)
    assert clean_name('Film4 Plus 1') == ('film4', True)
    assert clean_name('Sky Sports: F1') == ('sky sports f1', False)
    assert clean_name('Tom & Jerry') == ('tom and jerry', False)
    assert clean_name('ABC News Live') == ('abc news live', False)
    assert clean_name('Bloomberg TV+') != clean_name('Bloomberg TV')
    assert clean_name('Travel+Adventure') == clean_name('Travel + Adventure')


def _guide(*channels):
    return GuideIndex([GuideChannel(*channel) for channel in channels], ['a', 'b'])


def test_exact_id_wins_in_source_order():
    index = _guide(
        ('b', 'BBCOne.uk', ('BBC One',), 50),
        ('a', 'bbcone.uk', ('BBC One',), 10),
    )
    channels = [ServerChannel('u1', 'BBC One HD', epg_ids=('BBCOne.uk@HD',)),
                ServerChannel('u2', 'BBC One', epg_ids=('BBCOne.uk',)),
                ServerChannel('u3', 'Dave')]
    result = assign(channels, index, {})
    assert result['u1'].channel.source == 'a'
    assert result['u2'].channel.source == 'a'
    assert result['u1'].how == 'id'
    assert 'u3' not in result


def test_names_are_not_used_without_a_country_or_a_choice():
    index = _guide(('a', 'Dave.uk', ('Dave',), 5))
    assert assign([ServerChannel('u1', 'Dave')], index, {}) == {}


def test_choices_override_and_fall_back_to_id():
    index = _guide(('a', 'BBCOne.uk', ('BBC One',), 5), ('b', 'Dave.uk', ('Dave',), 5))
    channel = ServerChannel('u1', 'BBC One', epg_ids=('BBCOne.uk',))
    chosen = assign([channel], index, {'u1': Choice('b', 'Dave.uk', 60)})['u1']
    assert (chosen.channel.id, chosen.shift, chosen.how) == ('Dave.uk', 60, 'chosen')
    assert assign([channel], index, {'u1': Choice()}) == {}
    gone = assign([channel], index, {'u1': Choice('c', 'Gone.uk')})['u1']
    assert gone.channel.id == 'BBCOne.uk'


def test_suggestions_prefer_exact_names_and_the_region():
    index = _guide(
        ('a', 'FOX.us', ('FOX',), 5),
        ('a', 'FOX.uk', ('FOX',), 5),
        ('a', 'FoxNews.us', ('Fox News',), 5),
    )
    channel = ServerChannel('u1', 'UK: FOX HD')
    suggestions = index.suggest(channel, region='uk')
    assert [s.channel.id for s in suggestions[:2]] == ['FOX.uk', 'FOX.us']
    assert suggestions[0].score > suggestions[1].score
    assert all(s.channel.id != 'FoxNews.us' for s in suggestions)


def test_the_channels_own_country_beats_the_servers():
    index = _guide(('a', 'DiscoveryScience.us', ('Discovery Science',), 5))
    own = index.suggest(ServerChannel('u1', 'Discovery Science', epg_ids=('DiscoveryScience.in@SD',)), region='us')
    unknown = index.suggest(ServerChannel('u2', 'Discovery Science'), region='us')
    assert own[0].score < unknown[0].score
    assert not own[0].sure and unknown[0].sure
    similar = _guide(('a', 'Nickelodeon.uk', ('Nickelodeon',), 5)).suggest(ServerChannel('u3', 'Nickelodeonn'))
    assert not similar[0].sure


def test_plus_one_channel_reuses_the_main_guide_an_hour_later():
    index = _guide(('a', 'E4.uk', ('E4',), 5))
    suggestions = index.suggest(ServerChannel('u1', 'E4 +1'))
    assert suggestions[0].channel.id == 'E4.uk'
    assert suggestions[0].shift == PLUS_ONE_SHIFT
    # A "+1" guide is never offered for the channel itself.
    index = _guide(('a', 'E4Plus1.uk', ('E4 +1',), 5))
    assert index.suggest(ServerChannel('u1', 'E4')) == []


def test_similar_names_are_suggested_lower():
    index = _guide(('a', 'Nickelodeon.uk', ('Nickelodeon',), 5))
    suggestions = index.suggest(ServerChannel('u1', 'Nickelodeonn'))
    assert suggestions and suggestions[0].reason == 'similar name'
    assert suggestions[0].score < 0.94


def test_search_and_region():
    index = _guide(('a', 'BBCOne.uk', ('BBC One',), 5), ('a', 'Dave.uk', ('Dave',), 5))
    assert [c.id for c in index.search('bbc')] == ['BBCOne.uk']
    assert index.search('') == []
    channels = [ServerChannel('1', 'x', epg_ids=('A.uk',)), ServerChannel('2', 'y', epg_ids=('B.uk', 'C.de'))]
    assert main_region(channels) == 'uk'


def test_choice_round_trip():
    assert Choice.from_dict({'source': 's', 'id': 'i', 'shift': '60'}) == Choice('s', 'i', 60)
    assert Choice.from_dict('junk') is None
    assert Choice.from_dict(Choice('s', '', 0).to_dict()) == Choice('s', '', 0)


# Matching by name in the channel's own country

def _entry(ident, name, programmes=5, source='a'):
    return GuideChannel(source, ident, (name,), programmes)


UK_INDEX = GuideIndex([
    _entry('BBCOne.uk', 'UK - BBC One'), _entry('BBCOneLondon.uk', 'UK - BBC One London'),
    _entry('FOX.us2', 'FOX'), _entry('FOX.uk', 'FOX', programmes=0), _entry('Dave.us', 'Dave'),
    _entry('ITV3.uk', 'ITV3'), _entry('ITV3+1.uk', 'ITV3 +1'), _entry('Quest.uk', 'Quest'),
], ['a'])


@pytest.mark.parametrize('name, groups, found', [
    ('BBC ONE FHD', ('UK ✨ ENGLAND',), ('BBCOne.uk', 0)),
    ('UK: BBC One', (), ('BBCOne.uk', 0)),
    ('ITV3 +1', ('UK',), ('ITV3+1.uk', 0)),
    ('QUEST +1', ('England',), ('Quest.uk', 60)),
    ('FOX', ('USA | Movies',), ('FOX.us2', 0)),
    # The channel's own country counts more than its group's.
    ('US: FOX', ('UK ✨ ENGLAND',), ('FOX.us2', 0)),
    # Another country's channel, a guide without programmes, no country, and two.
    ('DAVE', ('UK ✨ ENGLAND',), None),
    ('FOX', ('UK ✨ ENGLAND',), None),
    ('FOX', (), None),
    ('FOX', ('Movies',), None),
    ('FOX', ('US Movies', 'UK Movies'), None),
])
def test_a_channel_takes_the_guide_with_its_name_in_its_country(name, groups, found):
    made = assign([ServerChannel('u', name, groups=groups)], UK_INDEX, {}).get('u')
    assert (made and (made.channel.id, made.shift)) == found
    assert made is None or made.how == 'name'


def test_the_users_choice_and_the_guide_id_come_before_the_name():
    channel = ServerChannel('u', 'BBC ONE', epg_ids=('Quest.uk',), groups=('UK',))
    assert assign([channel], UK_INDEX, {})['u'].how == 'id'
    assert assign([channel], UK_INDEX, {'u': Choice()}) == {}
    assert assign([channel], UK_INDEX, {'u': Choice('a', 'ITV3.uk')})['u'].channel.id == 'ITV3.uk'
    # An ID whose guide has no programmes gives way to a name that has them.
    empty = ServerChannel('u', 'BBC ONE', epg_ids=('FOX.uk',), groups=('UK',))
    assert assign([empty], UK_INDEX, {})['u'].channel.id == 'BBCOne.uk'


@pytest.mark.parametrize('text, country', [
    ('UK ✨ SPORT', 'uk'), ('|DE| Kino', 'de'), ('Deutschland', 'de'), ('GB | News', 'uk'), ('United Kingdom HD', 'uk'),
    ('It Movies', ''), ('HD Movies', ''), ('TV', ''), ('SPORT UK', ''), ('24/7', ''), ('', ''), (None, ''),
])
def test_the_country_a_group_names(text, country):
    assert named_country(text) == country


def test_matching_a_large_playlist_is_quick():
    import time

    channels = [ServerChannel(str(at), f'Channel {at} HD', groups=('UK ✨ ENGLAND',)) for at in range(50_000)]
    index = GuideIndex([_entry(f'C{at}.uk', f'Channel {at}') for at in range(20_000)], ['a'])
    begun = time.perf_counter()
    assert len(assign(channels, index, {})) == 20_000
    assert time.perf_counter() - begun < 5
