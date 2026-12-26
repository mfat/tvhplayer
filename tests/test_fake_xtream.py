"""The stand-in Xtream server answers as the app's present reader expects, and as the recorded replies do."""

import pytest
import requests

from tests.fake_xtream import FakeXtream
from tvhplayer.core import logs
from tvhplayer.core.errors import PlaylistError
from tvhplayer.core.playlist import XTREAM_AUTH_FAILED, load_xtream, parse_playlist


@pytest.fixture
def server():
    with FakeXtream() as fake:
        yield fake


def _ask(server, **params):
    reply = requests.get(f'{server.base}/player_api.php', timeout=10,
                         params=dict(username=server.user, password=server.password, **params))
    return reply.json()


def test_the_account_lists_its_channels_to_todays_reader(server):
    playlist = load_xtream(server.location)
    assert [entry.name for entry in playlist.entries] == ['News', 'Movie Channel']
    assert [name for name, _params in server.asked] == ['login', 'get_live_categories', 'get_live_streams']


def test_its_playlist_has_channels_movies_and_episodes(server):
    text = requests.get(server.location, timeout=10).text
    playlist = parse_playlist(text)
    assert [entry.name for entry in playlist.entries] == ['News', 'Movie Channel']
    assert playlist.films == len(server.movies) + 5
    assert server.address('movie', '501.mp4') in text and server.address('series', '9004.mkv') in text


def test_a_wrong_password_is_refused(server):
    with pytest.raises(PlaylistError) as info:
        load_xtream(server.location.replace('pass%20word', 'wrong'))
    assert str(info.value) == XTREAM_AUTH_FAILED


def test_a_failing_action_fails_the_import_and_no_other(server):
    server.status['get_live_streams'] = 500
    with pytest.raises(PlaylistError):
        load_xtream(server.location)
    assert _ask(server, action='get_vod_streams')[0]['stream_id'] == 501


def test_movies_and_shows_have_the_recorded_shape(server):
    movie = _ask(server, action='get_vod_streams')[1]
    assert (movie['stream_id'], movie['container_extension'], movie['stream_type']) == (502, 'mkv', 'movie')
    assert _ask(server, action='get_vod_info', vod_id=502)['movie_data']['container_extension'] == 'mkv'
    show = _ask(server, action='get_series_info', series_id=71)
    assert list(show['episodes']) == ['1', '2']
    assert [(e['id'], e['episode_num'], e['season']) for e in show['episodes']['2']] == [('9003', 1, 2), ('9004', 3, 2)]
    assert [season['season_number'] for season in show['seasons']] == [1, 2]
    assert 'series_id' not in show['info']
    assert server.count('get_series_info') == 1


def test_what_is_not_there_is_an_empty_answer(server):
    assert _ask(server, action='get_vod_info', vod_id=999) == {'info': []}
    assert _ask(server, action='get_series_info', series_id=999) == []
    assert _ask(server, action='get_vod_streams', category_id='999') == []


def test_no_address_of_it_shows_the_login_in_a_log(server):
    clean = logs.sanitize(server.playlist() + server.location)
    assert server.user not in clean and 'pass%20word' not in clean
