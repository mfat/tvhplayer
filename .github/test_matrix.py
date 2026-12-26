"""Select runners before requesting macOS. Run from the checkout root."""
import json
import os
import re
import subprocess
from pathlib import Path

# Match the Python versions shipped by the respective packages.
LINUX = dict(os="ubuntu-24.04", python="3.12")
WINDOWS = dict(os="windows-2025", python="3.13")
MAC = dict(os="macos-15", python="3.15")
FOCUSED = [
    "tests/test_main_menu.py", "tests/test_pyqt6_ui.py", "tests/test_a11y.py",
    "tests/test_player_toolbar.py", "tests/test_video_widget.py", "tests/test_mpv_player.py",
    "tests/test_frozen_libs.py", "tests/test_file_manager.py", "tests/test_autostart.py",
]
MAC_PATHS = {
    ".github/test_matrix.py", ".github/workflows/tests.yml", ".github/workflows/build-macos.yml",
    "packaging/render_icon.py", "tvhplayer/window_menu.py", "tvhplayer/player_toolbar.py",
    "tvhplayer/a11y.py", "tvhplayer/core/frozen_libs.py", *FOCUSED,
}


def needs_mac(base):
    # New branches and rewritten history may have no accessible comparison.
    if not base or not base.strip("0"):
        return True
    if subprocess.run(["git", "fetch", "--no-tags", "--depth=1", "origin", base]).returncode:
        return True
    diff = ["git", "diff", "--name-only", "--no-renames", "-z", base, "HEAD"]
    paths = subprocess.check_output(diff).decode(errors="replace").split("\0")
    if any(p in MAC_PATHS or (p.startswith("macos/") and not p.endswith(".md")) for p in paths):
        return True
    # Shared modules (especially tvhplayer.py) change frequently. Inspect
    # added and removed lines for platform branches and native menu handling.
    pattern = "darwin|macos|uses_menu_bar|setNativeMenuBar|MenuRole|FULLSCREEN_KEY|HELP_KEY"
    return bool(subprocess.check_output([*diff, "-i", "-G" + pattern, "--", "*.py"]))


def matrix(event, base="", platforms="", selection="", candidate=""):
    if candidate:
        return [LINUX, WINDOWS, MAC]
    if event == "schedule":
        return [MAC]
    if event == "workflow_dispatch":
        targets = {"all": [LINUX, WINDOWS], "macos": [], "no-macos": [LINUX, WINDOWS]}[platforms]
        files = selection.split()
        if files and platforms == "no-macos":
            raise ValueError("Select macos or all to use macos_tests")
        for name in files:
            if not re.fullmatch(r"tests/(?:[\w-]+/)*test_[\w-]+\.py", name) or not Path(name).is_file():
                raise ValueError(f"Expected a test file such as tests/test_main_menu.py, got {name!r}")
        if platforms != "no-macos":
            targets.append(dict(MAC, files=" ".join(files)))
        return targets
    targets = [LINUX, WINDOWS]
    if needs_mac(base):
        targets.append(dict(MAC, files=" ".join(FOCUSED)))
    return targets


if __name__ == "__main__":
    env = os.environ
    jobs = matrix(env["GITHUB_EVENT_NAME"], env["BASE"], env["PLATFORMS"],
                  env["MACOS_TESTS"], env["CANDIDATE"])
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        print("matrix=" + json.dumps({"include": jobs}), file=out)
