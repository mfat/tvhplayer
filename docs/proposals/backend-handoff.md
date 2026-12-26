# TVHplayer backend migration handoff

**Steps 1 to 5 are finished on `main`. What remains is step 6**, the checks on real desktops, and the open points listed under each step. Read [AGENTS.md](../../AGENTS.md) and the [design, code map and measurements](native-iptv-catalog.md) first. Check `git status --short` and recent commits before editing. Other sessions may have moved the work forward. Keep this checklist current by recording the commit, tests, open issues and next step for each completed item.

## Product decisions

- TVHeadend is one supported backend. Direct IPTV must work on a fresh install without a server. Remote TVHeadend must also work without a local server. On Windows only an explicit choice to use the built-in server may lead to WSL setup or repair.
- Each backend owns its sources. Show **one selected source**. For direct IPTV that means one playlist or account. For TVHeadend it means the selected server's own lineup. Never merge channel lists or search across sources. Identical names and guide IDs are legitimate across selections.
- Preserve existing TVHeadend imports, server profiles, credentials, guide mappings, recording rules and running jobs. Users choose the destination when adding a source. Do not move existing imports automatically.
- Huge playlists are a primary use case. Keep browsing, search, playback and cancellation responsive throughout a refresh. Faster performance than competing apps remains a goal that needs comparable measurements.

## Already delivered

| Commit | What the next contributor can rely on |
|---|---|
| `dfe2de8` | Direct HTTP(S) playback from M3U and Xtream live sources, optional initial TVHeadend setup, source picker, per-source SQLite catalog, indexed search, paged Qt model, offline reopen, refresh and removal. |
| `03d7064` | [Headendarr source review](headendarr-catalog-review.md) and the original password-change failure. The design also compares local Hypnotix, dopeIPTV and IPTVnator code. |
| `3320a36` | Direct Xtream keys scoped by source, account and provider stream ID. Playback constructs the URL on demand. Cache v1 can upgrade offline to v2 for Xtream. M3U stays at v1. Direct entry conversion runs in batches. The UI isolation test covers two playlists and one simulated server. |

The 60,000-stream password experiment previously lost 45,000 keys. All 60,000 survived after the fix. Repeated provider IDs remain manually playable and cannot auto-resume ambiguously. A provider reassigning a unique ID to a different station is still an open problem for unattended recording.

## 1. Finished — backend capabilities separate from the window

`core/source_session.py` holds the contract and `DirectSession`. `core/server_session.py` holds `ServerSession`.

- **`SourceInfo`** is the selected source before anything opens: settings key, name and `Capability` set. `_supports` in the window reads it for the guide, server and local recording, casting and administration. It gates buttons, menus, shortcuts and the callbacks behind them.
- **`SourceSession`** has `load`, `resolve` and `close`. `ServerSession` returns a `ServerSnapshot` and carries the whole `TvhBackend`. `DirectSession` returns a `CatalogSnapshot`: a revision, a first page of at most 100 channels, group counts and a page reader.
- **Ownership.** `ChannelFetch` owns a session until its list is shown. The window then keeps a direct session in `_session`, or detaches the server connection into `_backend`. `close_backend` ends both. A superseded fetch closes its own session.
- **Playback.** `_resolve_stream` serves every source except the built-in server's ready-made address. Replies are checked against the play generation and channel. Changing source stops a channel still waiting for its address. Reloading the same source asks the new revision again.
- `create_backend` refuses a `direct:` key. Live updates, reconnects and administration stay on `TvhBackend`.

To add a backend, supply its `SourceInfo` and `SourceSession` through `_source_info` and `_open_source_session`. The picker still lists only servers and direct playlists, so a real third backend also needs its own settings and picker entry.

Tests: `tests/test_source_session.py` (contract) and `tests/test_source_window.py` (a fake million-channel backend in the ordinary window: A → B → A while loading, a switch while an address is on its way, late replies and failures, timeouts, reload, removal, shutdown). A switch in the middle of a search relies on the existing page-token test and has no test of its own.

**Without Tvheadend's modules ([#113](https://github.com/mfat/tvhplayer/issues/113), first step).** Importing `DirectSession` or `ConfigStore`, and playing a playlist with `DirectSession`, loads no Tvheadend module. `tests/test_import_boundary.py` checks it in a fresh process and names those modules; add new ones to its list. What both kinds of source use is in modules of its own:

| Module in `core/` | Holds |
|---|---|
| `playlist.py` | Reading M3U and Xtream |
| `playlist_source.py` | `PlaylistSource`, its identity, update times and account, header and ID checks |
| `saved_servers.py` | How settings name saved servers |
| `stream_commands.py`, `playlist_sync.py`, `server_session.py` | Tvheadend only |

`core/__init__.py` imports nothing. Open: loading settings with a Windows DNS address still uses `windows_dns.py`, the window and `direct_features.py` still import Tvheadend's modules, and `guide_feeds.py`, `guide_update.py` and `models.py` still mix shared and server code.

Direct playback now shows the starting state and stops the previous channel before the address arrives, as server playback did already.

## 2. Finished — imports and source lifecycle

- **Fetch.** `core/playlist.py` → `fetch_source` saves the reply to a private `.part` file beside the catalog, then `read_source` yields entries from it. `iter_json_array` decodes the Xtream list item by item. `load_xtream` for TVHeadend imports is unchanged.
- **Import.** `core/catalog_import.py` reads files over 4 MiB in a spawned process, smaller ones on the fetch thread. Cancelling stops the process within about a second. The last committed list survives cancellation, a crash, a cut reply and a full disk.
- **Details.** The catalog's `detail` table holds the guide address, connection limit and expiry the provider gave.
- **Updates.** `update_every` and `last_updated` are saved for direct sources and checked each minute, for the selected one in `update_direct_when_due` and for the others, one at a time, in `update_others_when_due`. A failed update keeps the list and is tried again later.
- `python -m benchmarks.iptv_import [streams]` serves JSON from another process and measures the whole path.

- **TV Sources** (`TvSourcesDialog`) lists servers and direct sources. A direct one has its page in `direct_source_page.py`; a server has `NetworksView`, and its connection in its place. Both begin with `SourceHeader`. `AddSourceDialog` plays IPTV directly unless a server is chosen, and with `fixed` adds a network to one server. `DirectFeatures.update_source` reads any playlist again, shown or not. Editing keeps the source's id, so its favorites and recordings stay.

Open: competitor applications were not timed.

## 3. Finished — durable channel choices

`core/library.py` keeps `iptv-library.sqlite3` beside the settings, with rows only for channels the user chose. After every load `Library.reconcile` uses `Catalog.match`:

| After a refresh | Result |
|---|---|
| Same key, and the same name or guide ID | Kept |
| Same key, other name and other guide ID | `changed`: the user decides |
| Key gone, exactly one channel with the same name and guide ID, and it never had a twin | Followed |
| Anything else | `missing`: the user decides |

An M3U channel without a guide ID may be followed by its unique name. A damaged file is set aside and kept. The user's names and numbers are kept there too. `Catalog.customize` writes them into the list, so searching and sorting use them, and keeps the provider's in the `original` table, which `Catalog.match` reads. What the user left out of a list is a `Choice` in the same file (`left_group`, `left_out`). `Catalog.hide` writes the rows it leaves out into the list's `hidden` table, and every reader skips them; `match`, `stream` and the guide's `all_channels` still see all. Then `CatalogSnapshot.filtered` is set and the rows shown always come from `select`. Open: there is no backup or export.

## 4. Finished — guides apart from channel sources

`core/epg.py` is one file, `epg.sqlite3` beside the settings, with every guide this app reads itself. Its docstring describes the tables. `core/epg_update.py` fills it in a process of its own. Neither knows about playlists: a source is an id, and its channels come from an object with `lists()`, here `CatalogChannels`. The file can be thrown away. The user's choices (`guide`, `guide_shift`) are in the library.

- **Shared.** A guide is stored once for all sources, and online guides found for one source serve the others. A source's own guide is only for that source, since the same guide ID can be another station elsewhere. Channel lists stay separate.
- **Order.** A channel takes its own guide's station, then those in `binding`. Each begins where the one before it ends (`Wanted`), so two guides are never mixed at one time. Another guide is looked for when the first ends within three days. A station the user picked is taken alone.
- **Online guides** come through `search_guides` and `assign`, as for the built-in server, and from the same download cache. Four countries are searched per update. "+1" channels are shifted by themselves.
- **Reading** goes through `SourceGuide`: `wanted`, then `events`, `search` or `now_next`. `direct_features.py` → `GuideView` gives the guide window up to 500 channels.
- One real portal with an empty guide got programmes for 2,021 of 4,366 channels. A second source with the same channels took 23 s instead of 68 s and added nothing to the file but its bindings.

TVHeadend keeps its own guide, which also has what antennas and dishes send and which its recordings are made from. A server on another computer cannot be given a guide, so with **Find missing TV guides online** on its page in TV Sources (`filled_servers`, off by default) `server_guide.py` finds stations for its channels with nothing on, and `core/filled_guide.py` → `FilledBackend` adds their programmes to what the server answers. They have negative numbers and go through `record_programme`, which records by channel and time. Open: their guide cannot be chosen by hand. Programme types, images and series are not read, and an XMLTV time without a zone is taken as UTC.

## 5. Finished — native recording

`direct_recordings.py` runs planned and immediate recordings with FFmpeg through `LocalRecorder`. `open_stream` finds the saved channel and builds its address at the start time, so a new password is used and an uncertain channel is refused. A stream that ends or stays silent for 45 s is opened again and recorded into another file. After a restart, the rest of a running programme is recorded. Recordings planned from the guide use the padding in Settings (`early`, `late` in the library, schema 2); `start` and `stop` stay the programme's own, and padding ends when another recording needs its stream. A planned recording stops playback when the provider's limit is reached; other recordings wait for a free stream. Open: the computer is not woken for a recording, and the stream address is visible in the process list while FFmpeg runs, as for server recordings.

Stalker portals can be played directly as well, see [Stalker portals](../stalker-portals.md); existing imports stay on the built-in server. Direct channels are cast through `CastManager.play_stream`: `CastRelay` sends the provider's headers, tells the stream by its first bytes and converts MPEG-TS with FFmpeg. It was tested with a stand-in receiver, not a television. Additional providers need separate scope decisions. No automatic backend substitution.

## 6. Verification and release

Use the [checkout instructions](../../README.md), repository dependencies, pytest and a temporary profile. Ensure PyChromecast and PyYAML are available for relevant tests. Run from the repository root. Use local fixtures and block external requests. Run the slow integrations separately from benchmarks.

```sh
export QT_QPA_PLATFORM=offscreen
python -m pytest -q tests/test_iptv_catalog.py tests/test_playlist.py
python -m pytest -q tests/test_pyqt6_ui.py -k 'direct or native_page_cache'
python -m pytest -q tests/test_add_source.py tests/test_windows_backend_setup.py
python -m pytest -q -rs tests
python -m pytest -q -rs tests --run-slow
python -m pytest -q tests/test_playlist_sync.py::test_import_plays_refreshes_and_removes --run-slow --tb=short
python -m benchmarks.iptv_catalog 60000 400000 1000000
python -m benchmarks.iptv_qt 400000
python -m benchmarks.iptv_qt 1000000 --xc
python -m benchmarks.iptv_search 60000
python -m benchmarks.iptv_import 400000
python -m benchmarks.epg 200000 3000
git diff --check
```

**Last verification, steps 1 to 5.** Linux, offscreen Qt, system Python 3.14, tests run in parallel parts: 1,833 passed and four were skipped (three slow, one for Windows only). The three slow tests with a real TVHeadend passed separately. `test_import_plays_refreshes_and_removes` failed during `3320a36` and has passed twice since; its failure is unexplained. FFmpeg recorded a local test stream that dropped. No real provider, visible desktop, Windows or macOS was used.

| Measured once, on Linux | Result |
|---|---|
| 1,000,000 Xtream streams, 275 MiB of JSON | 68.0 s, timer p95 10.6 ms, longest gap 11.9 ms |
| Memory during that import | app 80 MiB, import process 85 MiB |
| Largest disk use during that import | 731 MiB |
| Cancelling it | 222 ms |
| 300,000 programmes, 72 MiB of XML | 16.1 s to import |
| Choosing 500 guide channels out of 200,000 | 10 ms |

- [ ] Linux — exercise X11 and Wayland, real playback, keyboard focus, resizing, DPI and packaged startup. The offscreen tests do not cover these.
- [ ] Windows — test installer and portable ZIP on a clean machine without WSL. Verify direct and remote use without setup, UAC or reboot prompts. Explicitly opt into the built-in server in a separate test. Verify cancellation, restart, upgrade and cache removal with open readers. See [first run](../builtin-first-run.md) and [packaging](../../windows/backend/README.md).
- [ ] macOS — test direct and remote playback, Unicode paths, permissions, app packaging, source switching and restart.
- [ ] All platforms — repeat with an upgraded profile containing existing server imports and recording rules. Verify settings and schedules survive. Record OS, packaging, tested integrations, skipped tests and performance results in the handoff.

## Starting a new session

> Read AGENTS.md, docs/proposals/backend-handoff.md and docs/proposals/native-iptv-catalog.md. Check the current branch and other contributors' changes. Continue with step 6 or an open point listed under the finished steps. Keep source lists separate and TVHeadend optional. Verify the change, update the checklist and commit only files belonging to the task. Do not push.
