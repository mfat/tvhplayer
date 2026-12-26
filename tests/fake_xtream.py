"""A stand-in for an Xtream Codes server, on this computer, with made-up titles.

Its replies have the shape recorded in docs/xtream-movies-and-series.md. A test can
make one action fail, hold it back, or cut it short, and reads what was asked.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

LIVE_CATEGORY, MOVIE_CATEGORY, SERIES_CATEGORY = '10', '20', '30'


def _movie(number, stream_id, name, extension='mp4'):
    return {
        'num': number, 'name': name, 'stream_type': 'movie', 'stream_id': stream_id,
        'stream_icon': f'https://pictures.invalid/movie-{stream_id}.jpg', 'rating': 7.1, 'rating_5based': 3.6,
        'added': '1700000000', 'category_id': MOVIE_CATEGORY, 'container_extension': extension,
        'custom_sid': '', 'direct_source': '',
    }


def _show(number, series_id, name):
    return {
        'num': number, 'name': name, 'series_id': series_id, 'cover': f'https://pictures.invalid/show-{series_id}.jpg',
        'plot': f'About {name}.', 'cast': 'A. Player, B. Actor', 'director': '', 'genre': 'Drama',
        'releaseDate': '2019-03-01', 'last_modified': '1700000000', 'rating': '8', 'rating_5based': 4,
        'backdrop_path': [f'https://pictures.invalid/back-{series_id}.jpg'], 'youtube_trailer': '',
        'episode_run_time': '45', 'category_id': SERIES_CATEGORY,
    }


def _episode(episode_id, show, season, number, title, extension='mkv'):
    return {
        'id': str(episode_id), 'episode_num': number, 'title': f'{show} - S{season:02d}E{number:02d} - {title}',
        'container_extension': extension,
        'info': {'tmdb_id': 0, 'releasedate': '2019-03-01', 'plot': '', 'duration_secs': 2700, 'duration': '00:45:00',
                 'movie_image': f'https://pictures.invalid/episode-{episode_id}.jpg', 'rating': 0, 'season': str(season)},
        'custom_sid': '', 'added': '1700000000', 'season': season, 'direct_source': '',
    }


class FakeXtream:
    """``with FakeXtream() as server:`` then ``server.location`` is what a user would save."""

    def __init__(self, user='viewer', password='pass word'):
        self.user, self.password = user, password
        self.account = {'auth': 1, 'status': 'Active', 'exp_date': '4102444800', 'is_trial': '0',
                        'active_cons': '0', 'created_at': '1600000000', 'max_connections': '1',
                        'allowed_output_formats': ['m3u8', 'ts', 'rtmp']}
        self.live = [
            {'num': 1, 'name': 'News', 'stream_type': 'live', 'stream_id': 101, 'stream_icon': '',
             'epg_channel_id': 'news.example', 'added': '1700000000', 'category_id': LIVE_CATEGORY,
             'custom_sid': '', 'tv_archive': 0, 'direct_source': '', 'tv_archive_duration': 0},
            {'num': 2, 'name': 'Movie Channel', 'stream_type': 'live', 'stream_id': 102, 'stream_icon': '',
             'epg_channel_id': '', 'added': '1700000000', 'category_id': LIVE_CATEGORY,
             'custom_sid': '', 'tv_archive': 0, 'direct_source': '', 'tv_archive_duration': 0},
        ]
        self.movies = [_movie(1, 501, 'Harbour Lights (2019)'), _movie(2, 502, 'The Long Field (2021)', 'mkv')]
        self.shows = [_show(1, 71, 'North Bay'), _show(2, 72, 'Second Shift')]
        # Episodes by show, then by season. Season numbers are text, as the server sends them.
        self.episodes = {
            71: {'1': [_episode(9001, 'North Bay', 1, 1, 'Arrival'), _episode(9002, 'North Bay', 1, 2, 'Low Tide')],
                 '2': [_episode(9003, 'North Bay', 2, 1, 'Return'), _episode(9004, 'North Bay', 2, 3, 'Drift')]},
            72: {'1': [_episode(9101, 'Second Shift', 1, 1, 'Monday', 'mp4')]},
        }
        self.categories = {
            'live': [{'category_id': LIVE_CATEGORY, 'category_name': 'General', 'parent_id': 0}],
            'vod': [{'category_id': MOVIE_CATEGORY, 'category_name': 'Films | 2019', 'parent_id': 0}],
            'series': [{'category_id': SERIES_CATEGORY, 'category_name': 'Series | Drama', 'parent_id': 0}],
        }
        # What a test sets: an HTTP status for an action, an Event an action waits for,
        # or a number of bytes after which the reply to an action is cut.
        self.status, self.hold, self.cut = {}, {}, {}
        # Every request in order: (action or path, parameters). ``started`` is set when one arrives.
        self.asked = []
        self.started = threading.Event()
        self._lock = threading.Lock()
        self._server = self._thread = None

    def __enter__(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                fake._answer(self)

            def log_message(self, *_args):
                pass

        self._server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, name='fake-xtream', daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_error):
        for event in self.hold.values():
            event.set()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(5)

    @property
    def base(self):
        return f'http://127.0.0.1:{self._server.server_address[1]}'

    @property
    def location(self):
        return f'{self.base}/get.php?username={quote(self.user, safe="")}&password={quote(self.password, safe="")}'

    def count(self, action):
        with self._lock:
            return sum(1 for name, _params in self.asked if name == action)

    def address(self, kind, name):
        """Where the server plays ``name``: ``kind`` is 'live', 'movie' or 'series'."""
        return f'{self.base}/{kind}/{quote(self.user, safe="")}/{quote(self.password, safe="")}/{name}'

    def series_info(self, series_id):
        show = next((show for show in self.shows if show['series_id'] == series_id), None)
        if show is None:
            return []  # What the server says of a show it does not have.
        seasons = self.episodes.get(series_id, {})
        return {
            'seasons': [{'air_date': '2019-03-01', 'episode_count': len(episodes), 'id': 1000 + int(number),
                         'name': f'Season {number}', 'overview': '', 'season_number': int(number),
                         'cover': show['cover'], 'cover_big': show['cover']} for number, episodes in seasons.items()],
            'info': {key: value for key, value in show.items() if key not in ('num', 'series_id')},
            'episodes': seasons,
        }

    def vod_info(self, vod_id):
        movie = next((movie for movie in self.movies if movie['stream_id'] == vod_id), None)
        if movie is None:
            return {'info': []}  # What the server says of a movie it does not have.
        return {
            'info': {'tmdb_id': 0, 'name': movie['name'], 'o_name': movie['name'], 'cover_big': movie['stream_icon'],
                     'movie_image': movie['stream_icon'], 'releasedate': '2019-03-01', 'youtube_trailer': None,
                     'director': 'C. Director', 'actors': 'A. Player', 'cast': 'A. Player',
                     'description': 'A made-up film.', 'plot': 'A made-up film.', 'genre': 'Drama',
                     'backdrop_path': [], 'duration_secs': 5400, 'duration': '01:30:00', 'bitrate': 0, 'rating': 7.1},
            'movie_data': {key: movie[key] for key in ('stream_id', 'name', 'added', 'category_id',
                                                       'container_extension', 'custom_sid', 'direct_source')},
        }

    def playlist(self):
        """What get.php sends: channels without a kind in the address, then movies and episodes."""
        login = f'{quote(self.user, safe="")}/{quote(self.password, safe="")}'
        lines = ['#EXTM3U']
        for row in self.live:
            lines += [f'#EXTINF:-1 tvg-id="{row["epg_channel_id"]}" tvg-name="{row["name"]}" tvg-logo="" '
                      f'group-title="General",{row["name"]}', f'{self.base}/{login}/{row["stream_id"]}']
        for row in self.movies:
            lines += [f'#EXTINF:-1 tvg-id="" tvg-name="{row["name"]}" tvg-logo="{row["stream_icon"]}" '
                      f'group-title="Films | 2019",{row["name"]}',
                      f'{self.base}/movie/{login}/{row["stream_id"]}.{row["container_extension"]}']
        for show in self.shows:
            for season, episodes in self.episodes.get(show['series_id'], {}).items():
                for episode in episodes:
                    name = f'{show["name"]} S{int(season):02d} E{episode["episode_num"]:02d}'
                    lines += [f'#EXTINF:-1 tvg-id="" tvg-name="{name}" tvg-logo="{show["cover"]}" '
                              f'group-title="Series | Drama",{name}',
                              f'{self.base}/series/{login}/{episode["id"]}.{episode["container_extension"]}']
        return '\n'.join(lines) + '\n'

    def _reply(self, action, params):
        if action is None:
            return {'user_info': dict(self.account, username=self.user, password=self.password, message='Welcome'),
                    'server_info': {'url': '127.0.0.1', 'port': str(self._server.server_address[1]),
                                    'https_port': '0', 'server_protocol': 'http', 'rtmp_port': '0',
                                    'timezone': 'UTC', 'timestamp_now': 1700000000, 'time_now': '2023-11-14 22:13:20'}}
        if action in ('get_live_categories', 'get_vod_categories', 'get_series_categories'):
            return self.categories[action[4:-11]]
        rows = {'get_live_streams': self.live, 'get_vod_streams': self.movies, 'get_series': self.shows}.get(action)
        if rows is not None:
            category = params.get('category_id')
            return rows if category is None else [row for row in rows if row['category_id'] == category]
        if action == 'get_vod_info':
            return self.vod_info(_number(params.get('vod_id')))
        if action == 'get_series_info':
            return self.series_info(_number(params.get('series_id')))
        return []

    def _answer(self, request):
        parts = urlsplit(request.path)
        params = {key: values[0] for key, values in parse_qs(parts.query).items()}
        login_ok = params.get('username') == self.user and params.get('password') == self.password
        if parts.path == '/player_api.php':
            action = params.get('action')
            name = action or 'login'
            body = json.dumps(self._reply(action, params) if login_ok else {'user_info': {'auth': 0}}).encode()
            kind = 'application/json'
        elif parts.path == '/get.php':
            name, body, kind = 'get.php', (self.playlist() if login_ok else '').encode(), 'audio/x-mpegurl'
        else:
            name, body, kind = parts.path, b'not a real stream', 'application/octet-stream'
        with self._lock:
            self.asked.append((name, params))
        self.started.set()
        hold = self.hold.get(name)
        if hold is not None:
            hold.wait(30)
        status = self.status.get(name, 200)
        cut = self.cut.get(name)
        try:
            request.send_response(status)
            request.send_header('Content-Type', kind)
            request.send_header('Content-Length', str(len(body)))
            request.end_headers()
            if status == 200:
                request.wfile.write(body if cut is None else body[:cut])
        except OSError:
            pass  # The client gave up.


def _number(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return None
