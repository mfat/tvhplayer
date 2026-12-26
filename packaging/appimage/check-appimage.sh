#!/bin/sh
# Check that an AppImage's own Python, Qt, libmpv, ffmpeg and Tvheadend start.
#
#   check-appimage.sh APPIMAGE
#
# Runs without a display (Qt's offscreen platform) and without FUSE.
set -eu

[ $# -eq 1 ] || { echo "usage: $0 APPIMAGE" >&2; exit 2; }
image=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
"$image" --appimage-extract >/dev/null
root=$work/squashfs-root

# An image may be built without it, see LEAVE_OUT in build-appimage.sh.
if [ -x "$root/usr/bin/tvheadend" ]; then "$root/usr/bin/tvheadend" --version; fi
"$root/usr/bin/ffmpeg" -hide_banner -version | head -n 1
cd "$root/usr/share/tvhplayer"
QT_QPA_PLATFORM=offscreen PATH="$root/usr/bin:$PATH" "$root/usr/bin/tvhplayer-python3" -s -c '
import sys
from PyQt6 import QtDBus, QtOpenGLWidgets, QtSvg, QtWidgets  # noqa: F401
app = QtWidgets.QApplication([])
import mpv
player = mpv.MPV(vo="null")
print("Python", sys.version.split()[0], "| Qt", app.platformName(), "|", player.mpv_version)
player.terminate()
import pychromecast, psutil, requests, xdg  # noqa: F401
from pathlib import Path
import local_server
from core.chromecast import CastManager
from core.engine import mpv_missing
found = local_server.find_bundled_binary()
assert local_server.PRESENT == Path(sys.argv[1]).exists() == (found is not None), found
import tvhplayer  # noqa: F401
assert mpv_missing() == "", f"mpv missing: {mpv_missing()}"
assert Path("icons/cast.svg").is_file(), "cast.svg missing from the AppImage"
assert CastManager(None).available, CastManager(None).unavailable_reason
print("AppImage check passed")
' "$root/usr/bin/tvheadend"
