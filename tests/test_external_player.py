"""Opening a stream in another program: which there are, and what each is told."""

import subprocess

import pytest

from tvhplayer.core.external_player import command, find_players, launch

ADDRESS = 'http://tv.example/movie/user/pass/7.mkv?x=1'


def test_the_programs_on_this_computer_are_found_in_a_fixed_order():
    have = {'mpv': '/usr/bin/mpv', 'vlc': '/usr/bin/vlc'}
    assert find_players('linux', have.get, lambda path: False, {}) == ['/usr/bin/vlc', '/usr/bin/mpv']
    assert find_players('linux', {}.get, lambda path: False, {}) == []
    windows = find_players('win32', {}.get, lambda path: 'VLC' in path, {'ProgramFiles': r'C:\Program Files'})
    assert len(windows) == 1 and windows[0].endswith('vlc.exe') and 'Program Files' in windows[0]
    mac = find_players('darwin', {'mpv': '/opt/bin/mpv'}.get, lambda path: 'VLC.app' in path, {})
    assert mac == ['/opt/bin/mpv', '/Applications/VLC.app/Contents/MacOS/VLC']


@pytest.mark.parametrize('player, words', [
    ('/usr/bin/mpv', ['/usr/bin/mpv', '--http-header-fields-append=User-Agent: Player/1, 2',
                      '--http-header-fields-append=Referer: https://one.example/', '--force-media-title=Harbour Lights',
                      '--', ADDRESS]),
    (r'C:\Program Files\VideoLAN\VLC\vlc.exe'.replace('\\', '/'),
     ['C:/Program Files/VideoLAN/VLC/vlc.exe', '--http-user-agent=Player/1, 2', '--http-referrer=https://one.example/',
      '--meta-title=Harbour Lights', '--', ADDRESS]),
    ('/usr/bin/some-player', ['/usr/bin/some-player', ADDRESS]),
])
def test_each_program_is_told_the_address_and_what_it_can_take_of_the_headers(player, words):
    headers = {'User-Agent': 'Player/1, 2', 'Referer': 'https://one.example/'}
    assert command(player, ADDRESS, headers, 'Harbour Lights') == words


def test_an_address_is_never_read_as_an_option():
    assert command('/usr/bin/mpv', '--script=/tmp/x.lua')[-2:] == ['--', '--script=/tmp/x.lua']
    assert command('/usr/bin/vlc', '-I rc')[-2:] == ['--', '-I rc']
    assert command('/usr/bin/mpv', ADDRESS) == ['/usr/bin/mpv', '--', ADDRESS]


def test_the_program_is_started_and_left_alone():
    started = []
    launch('/usr/bin/mpv', ADDRESS, popen=lambda words, **more: started.append((words, more)))
    words, more = started[0]
    assert words == ['/usr/bin/mpv', '--', ADDRESS]
    assert more['stdin'] == more['stdout'] == more['stderr'] == subprocess.DEVNULL
    with pytest.raises(OSError):
        launch('/nowhere/at/all/player', ADDRESS)
