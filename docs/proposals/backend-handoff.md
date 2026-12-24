# TVHplayer backend migration handoff

**Resume at step 2 or 3.** Step 1 is finished on `main`: `48eb597` adds the contract and the next commit routes the window through it. Read [AGENTS.md](../../AGENTS.md) and the [design, code map and measurements](native-iptv-catalog.md) first. Check `git status --short` and recent commits before editing. Other sessions may have moved the work forward. Keep this checklist current by recording the commit, tests, open issues and next step for each completed item.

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

`core/source_session.py` holds the contract.

- **`SourceInfo`** is the selected source before anything opens: settings key, name and `Capability` set. `_supports` in the window reads it for the guide, server and local recording, casting and administration. It gates buttons, menus, shortcuts and the callbacks behind them.
- **`SourceSession`** has `load`, `resolve` and `close`. `ServerSession` returns a `ServerSnapshot` and carries the whole `TvhBackend`. `DirectSession` returns a `CatalogSnapshot`: a revision, a first page of at most 100 channels, group counts and a page reader.
- **Ownership.** `ChannelFetch` owns a session until its list is shown. The window then keeps a direct session in `_session`, or detaches the server connection into `_backend`. `close_backend` ends both. A superseded fetch closes its own session.
- **Playback.** `_resolve_stream` serves every source except the built-in server's ready-made address. Replies are checked against the play generation and channel. Changing source stops a channel still waiting for its address. Reloading the same source asks the new revision again.
- `create_backend` refuses a `direct:` key. Live updates, reconnects and administration stay on `TvhBackend`.

To add a backend, supply its `SourceInfo` and `SourceSession` through `_source_info` and `_open_source_session`. The picker still lists only servers and direct playlists, so a real third backend also needs its own settings and picker entry.

Tests: `tests/test_source_session.py` (contract) and `tests/test_source_window.py` (a fake million-channel backend in the ordinary window: A → B → A while loading, a switch while an address is on its way, late replies and failures, timeouts, reload, removal, shutdown). A switch in the middle of a search relies on the existing page-token test and has no test of its own.

Direct playback now shows the starting state and stops the previous channel before the address arrives, as server playback did already.

## 2. Import performance and source lifecycle

This work can proceed independently of step 1. Coordinate any edits to the shared window.

- [ ] Add a benchmark using local serialized Xtream responses. The current `--xc` probe starts from decoded Python objects and excludes network and JSON costs. Measure fetch, decode, conversion, index build, commit, first paint and reopen separately. Record peak RSS, database plus WAL and scratch space, timer p95/max and cancellation latency.
- [ ] Investigate `core/playlist.py` → `_xtream_json` and `_xtream_data`. The full decoded response remains in memory. Direct M3U retains input bytes up to 256 MiB. Compare incremental decoding with a worker process using the same fixtures. Choose based on measured stalls and memory. Keep slow network waits outside the writer transaction. Preserve the full URL behavior of `load_xtream` for TVHeadend imports.
- [ ] Stress `Catalog.replace`, `page`, `select`, `locate` and `stream` with concurrent readers, burst searches, short terms, multilingual names, sparse groups, deep jumps, custom sorts and duplicate IDs spanning batches. Test failed authentication, disk full, interrupted migration, source removal with an open reader and restart. Keep the last committed revision recoverable.
- [ ] Verify source editing and refresh behavior from the picker through restart. Preserve source IDs on password rotation, reject stale credentials and keep the original playlist file on removal. Audit refresh scheduling, account status and per-source settings before exposing new controls.
- [ ] Reproduce at 60,000, 400,000 and 1,000,000 channels. Current warm p95 targets are under 10 ms for 100 random rows and under 50 ms for the first 100 indexed hits. Compare actual competitor applications only with matching hardware, input, filters, ordering and duplicate semantics. The current SQLite comparison is an isolated query benchmark.

**Known limit.** A separate Linux offscreen million-stream run took 49.78 s to import, reached the last burst search result in 6.70 ms and used 521 MiB peak RSS including the fixture. The longest timer gap was 132 ms, reaching 445 ms during a concurrent test run. Python garbage collections reached 119 ms. Keep these figures separate from end-to-end provider performance.

## 3–5. Remaining feature work

These are proposed milestones. Enable a feature by adding its `Capability` to the source. The product decisions above apply to all of them.

- [ ] **3. Durable channel choices.** Keep favorites, overrides, guide assignments and future schedules outside the disposable catalog. Scope records by backend and source. Allocate records only for saved or customized channels. Specify migration, removal and recovery before writing the store. Test rotating M3U links, duplicate or reused IDs, missing feeds and cache rebuilds. Require explicit resolution of ambiguous matches. Any future alternate feeds stay within the chosen source.
- [ ] **4. Native guide.** Build on capabilities and durable overrides. Import XMLTV in a cancellable worker, publish a complete revision, index by source, guide ID and time, and request bounded windows. Test time zones, repeated IDs, broken downloads, missing events and switching sources mid-refresh. Keep the server guide independent.
- [ ] **5. Native recording.** Build on capabilities and durable bindings. Define connection limits, conflict handling, sleep/restart behavior, output recovery, deletion and shutdown policy before enabling controls. Resolve current credentials at start. Test immediate and scheduled recordings, interrupted output, disk exhaustion and source removal. Never redirect a scheduled job to another provider. Preserve server DVR and local recording behavior.

Direct casting, additional providers and migrating Stalker away from the built-in server need separate scope decisions. Keep unsupported operations unavailable until implemented and verified. No automatic backend substitution.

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
git diff --check
```

**Last verification, step 1.** Linux, offscreen Qt, system Python 3.14. All 1,743 tests that apply here passed, run in parallel parts. Four were skipped: three slow ones and one for Windows only. The three slow tests with a real TVHeadend passed separately, including `test_import_plays_refreshes_and_removes`, which failed during `3320a36`. It passed once and its earlier failure is unexplained. The 400,000-stream Xtream probe before and after: import 19.88 s and 17.86 s, last search result 5.70 ms and 7.33 ms, longest timer gap 63.87 ms and 66.34 ms, one run each. Windows, macOS, a visible desktop and real playback were not checked.

- [ ] Linux — exercise X11 and Wayland, real playback, keyboard focus, resizing, DPI and packaged startup. The offscreen tests do not cover these.
- [ ] Windows — test installer and portable ZIP on a clean machine without WSL. Verify direct and remote use without setup, UAC or reboot prompts. Explicitly opt into the built-in server in a separate test. Verify cancellation, restart, upgrade and cache removal with open readers. See [first run](../builtin-first-run.md) and [packaging](../../windows/backend/README.md).
- [ ] macOS — test direct and remote playback, Unicode paths, permissions, app packaging, source switching and restart.
- [ ] All platforms — repeat with an upgraded profile containing existing server imports and recording rules. Verify settings and schedules survive. Record OS, packaging, tested integrations, skipped tests and performance results in the handoff.

## Starting a new session

> Read AGENTS.md, docs/proposals/backend-handoff.md and docs/proposals/native-iptv-catalog.md. Check the current branch and other contributors' changes. Continue with the first unfinished step, starting with the source session contract and adapter tests if still pending. Keep source lists separate and TVHeadend optional. Verify the change, update the checklist and commit only files belonging to the task. Do not push.
