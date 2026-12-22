"""A small Stalker portal on this computer, for tests."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

MAC = '00:1A:79:12:34:56'
VIDEO = b'G' * 400_000


class FakePortal:
    def __init__(self, **options):
        self.options = dict(login='', reject=False, simple=False, signed=False, relative=False, hls=False,
                            count=3, empty_lists=0, paged=False, short=0, garbage=False, adult=0, guide=None, guide_limit=999, guide_cut=0, xmltv=True, adult_fails=False, cmd="", reply=None, endless=False, video=VIDEO)
        self.options.update(options)
        self.token = 0
        self.authed = False
        self.links = set()
        self.made = 0
        self.asked = []
        self.wrong = []
        self.gate = threading.Event()
        self.gate.set()
        self.ending = threading.Event()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                try:
                    fake.answer(self)
                except OSError:
                    pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_port
        self.address = f'http://127.0.0.1:{self.port}/c/'
        threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True).start()

    def close(self):
        self.gate.set()
        self.ending.set()
        self.server.shutdown()
        self.server.server_close()

    def count(self, action):
        return self.asked.count(action)

    def rows(self):
        return [{
            'id': str(number), 'name': f'Channel {number}', 'number': str(number), 'tv_genre_id': '1',
            'xmltv_id': f'ch{number}.nl' if self.options['xmltv'] else '', 'logo': f'{number}.png',
            'cmd': f'ffrt http://localhost/ch/{number}%3A2', 'use_http_tmp_link': '1', 'use_load_balancing': '0',
        } for number in range(1, self.options['count'] + 1)]

    def answer(self, handler):
        opt = self.options

        def send(body, kind='application/json', code=200, headers=()):
            handler.send_response(code)
            handler.send_header('Content-Type', kind)
            handler.send_header('Content-Length', str(len(body)))
            for name, value in headers:
                handler.send_header(name, value)
            handler.end_headers()
            handler.wfile.write(body)

        def js(value):
            send(json.dumps({'js': value}).encode())

        parts = urlsplit(handler.path)
        login = f'Bearer T{self.token}'
        if parts.path.startswith('/live/'):
            name = parts.path[6:]
            if name not in self.links:
                return send(b'', code=404)
            self.links.discard(name)
            if opt['signed'] and handler.headers.get('Authorization') != login:
                return send(b'', code=403)
            if not opt['signed'] and handler.headers.get('Cookie'):
                self.wrong.append('login sent with a stream that does not need it')
            if opt['hls']:
                return send(b'#EXTM3U\n', 'application/vnd.apple.mpegurl')
            if opt['endless']:
                handler.send_response(200)
                handler.end_headers()
                while not self.ending.wait(0.01):
                    handler.wfile.write(VIDEO)
                return None
            return send(opt['video'], 'video/mp2t')
        if parts.path != '/portal.php':
            return send(b'', code=404)
        query = {key: value[0] for key, value in parse_qs(parts.query).items()}
        action = query['action']
        self.asked.append(action)
        self.gate.wait(20)
        if opt['garbage']:
            return send(b'<html>hello</html>')
        if f'mac={MAC};' not in handler.headers.get('Cookie', ''):
            self.wrong.append('mac')
        if action != 'get_profile' and 'sn' in query or 'device_id' in query and not opt['login']:
            self.wrong.append('invented identity')
        if opt['simple'] and action in ('handshake', 'get_profile', 'get_events', 'do_auth'):
            return send(b'', code=404)
        if action == 'handshake':
            self.token += 1
            return js({'token': f'T{self.token}'})
        if not opt['simple'] and handler.headers.get('Authorization') != login:
            return send(b'Authorization failed.', 'text/html')
        if action == 'get_profile':
            if opt['reject']:
                return js({'status': 1, 'msg': 'device conflict'})
            status = 2 if opt['login'] and not self.authed else 0
            return js({'status': status, 'watchdog_timeout': 1662, 'playback_limit': 3})
        if action == 'do_auth':
            self.authed = query.get('password') == opt['login']
            return js(self.authed)
        if action == 'get_all_channels':
            if opt['paged']:
                return js(False)
            if opt['empty_lists']:
                opt['empty_lists'] -= 1
                return js({'data': []})
            return js({'total_items': opt['count'], 'data': self.rows()})
        if action == 'get_ordered_list':
            page = int(query['p'])
            if query['genre'] == '9':
                if opt['adult_fails']:
                    return send(b'', code=500)
                rows = [dict(self.rows()[0], id=f'9{at}', name=f'Late {at}', tv_genre_id='9')
                        for at in range(opt['adult'])]
                return js({'total_items': len(rows), 'data': rows[(page - 1) * 2:page * 2]})
            rows = self.rows()[(page - 1) * 2:page * 2] if opt['paged'] else []
            if opt['short'] and page > opt['short']:
                rows = []
            return js({'total_items': opt['count'], 'data': rows})
        if action == 'get_genres':
            return js([{'id': '*', 'title': 'All'}, {'id': '1', 'title': 'news'}]
                      + ([{'id': '9', 'title': 'For adults', 'censored': 1}] if opt['adult'] else []))
        if action == 'get_epg_info':
            if int(query['period']) > opt['guide_limit']:
                return send(b'Fatal error: Allowed memory size exhausted', code=500)
            if opt['guide_cut']:
                opt['guide_cut'] -= 1
                return send(json.dumps({'js': {'data': opt['guide']}}).encode()[:-30])
            return js({'data': opt['guide'] or []})
        if action == 'create_link':
            if opt['reply'] is not None:
                return js(opt['reply'])
            if query['cmd'] and not query['cmd'].endswith(':2'):
                self.wrong.append(f"cmd {query['cmd']}")
            self.made += 1
            name = f'secret{self.made}'
            self.links.add(name)
            return js({'cmd': f'ffmpeg /live/{name}' if opt['relative']
                       else f'ffmpeg http://127.0.0.1:{self.port}/live/{name}'})
        return js({})
