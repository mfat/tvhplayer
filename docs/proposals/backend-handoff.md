# TVHplayer backend migration handoff

**Resume at step 1.** The implementation checkpoint is `3320a36` on `main`. Read [AGENTS.md](../../AGENTS.md) and the [design, code map and measurements](native-iptv-catalog.md) first. Check `git status --short` and recent commits before editing. Other sessions may have moved the work forward. Keep this checklist current by recording the commit, tests, open issues and next step for each completed item.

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

## 1. Next change — separate backend capabilities from the window

Aim for a first commit containing a minimal source session interface, two adapters and contract tests. Keep existing UI behavior. A later commit can switch the window to the interface. Names below describe responsibilities and are proposals.

- [ ] Trace `TVHeadendClient.fetch_channels` → `ChannelFetch` → `_on_channels_loaded` → `_channels_prepared` → `ChannelTableModel` in `tvhplayer/tvhplayer.py` and `tvhplayer/channel_view.py`. Trace `_play_direct_channel`, `_play_last_channel`, `_adopt_backend`, `close_backend` and source removal. Record who owns the worker, session, reader and playback job at each transition.
- [ ] Define a small interface in `tvhplayer/core/` for selected source identity, supported operations, cancellable load, stream resolution and close. A load result must represent either the existing server snapshot or a revision with a bounded first page, group counts and page reader. Stream resolution must preserve request headers. Keep credentials out of row data, identifiers, diagnostics and error displays.
- [ ] Wrap `core/direct_playlist.py` and the existing `core/backend.py` factory. Keep `TvhBackend`, HTTP and HTSP available to existing server callers. A direct source must never pass its `direct:<state_id>` routing key to the server factory. Keep TVHeadend live updates, reconnects, service lookups and administration in its adapter. See the [TVHeadend contract](../backend.md) and [DVR contract](../dvr-backend.md).
- [ ] Test a fake third backend with a very large reported size, one page and a delayed stream resolver. Assert that opening it never starts TVHeadend, requests WSL, loads all channels or needs server-only methods. Exercise timeout, cancellation, repeated close and late completion.
- [ ] Route loading and playback through the interface. Replace scattered source-type checks for guide, recording, casting, server management and other actions with capability checks. Check menus, keyboard shortcuts and callbacks as well as toolbar buttons. Preserve permissions and readiness checks on supported server operations.
- [ ] Switch A → B → A during fetch, search and URL resolution. Reject stale replies using the active request generation, source, revision and playback generation as applicable. A late failure must never replace the current list. Close superseded resources without blocking Qt. Verify that recording jobs retain their original owner.

**Exit check.** The fake backend loads and plays through the ordinary window path. All existing direct and server tests pass or have an independently reproduced baseline issue. Direct startup, remote startup and selecting the built-in server remain separate paths.

## 2. Import performance and source lifecycle

This work can proceed independently of step 1. Coordinate any edits to the shared window.

- [ ] Add a benchmark using local serialized Xtream responses. The current `--xc` probe starts from decoded Python objects and excludes network and JSON costs. Measure fetch, decode, conversion, index build, commit, first paint and reopen separately. Record peak RSS, database plus WAL and scratch space, timer p95/max and cancellation latency.
- [ ] Investigate `core/playlist.py` → `_xtream_json` and `_xtream_data`. The full decoded response remains in memory. Direct M3U retains input bytes up to 256 MiB. Compare incremental decoding with a worker process using the same fixtures. Choose based on measured stalls and memory. Keep slow network waits outside the writer transaction. Preserve the full URL behavior of `load_xtream` for TVHeadend imports.
- [ ] Stress `Catalog.replace`, `page`, `select`, `locate` and `stream` with concurrent readers, burst searches, short terms, multilingual names, sparse groups, deep jumps, custom sorts and duplicate IDs spanning batches. Test failed authentication, disk full, interrupted migration, source removal with an open reader and restart. Keep the last committed revision recoverable.
- [ ] Verify source editing and refresh behavior from the picker through restart. Preserve source IDs on password rotation, reject stale credentials and keep the original playlist file on removal. Audit refresh scheduling, account status and per-source settings before exposing new controls.
- [ ] Reproduce at 60,000, 400,000 and 1,000,000 channels. Current warm p95 targets are under 10 ms for 100 random rows and under 50 ms for the first 100 indexed hits. Compare actual competitor applications only with matching hardware, input, filters, ordering and duplicate semantics. The current SQLite comparison is an isolated query benchmark.

**Known limit.** A separate Linux offscreen million-stream run took 49.78 s to import, reached the last burst search result in 6.70 ms and used 521 MiB peak RSS including the fixture. The longest timer gap was 132 ms, reaching 445 ms during a concurrent test run. Python garbage collections reached 119 ms. Keep these figures separate from end-to-end provider performance.

## 3–5. Remaining feature work

These are proposed milestones. The product decisions above apply to all of them.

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

**Last verification during development of `3320a36`.** Linux offscreen Qt. The focused selection passed 62 tests. The slow-inclusive run recorded 1,626 passed, one skipped and one failure. Additional regression cases were checked separately. The failing test above reported the generated FFmpeg `Tone` channel as unavailable. One retry disconnected while reading it. The same availability failure reproduced in an isolated checkout of parent `03d7064` with the same TVHeadend binary. Investigate this separately by capturing TVHeadend and FFmpeg logs with a temporary server profile. Keep the assertion intact and report the result on each run.

- [ ] Linux — exercise X11 and Wayland, real playback, keyboard focus, resizing, DPI and packaged startup. The offscreen tests do not cover these.
- [ ] Windows — test installer and portable ZIP on a clean machine without WSL. Verify direct and remote use without setup, UAC or reboot prompts. Explicitly opt into the built-in server in a separate test. Verify cancellation, restart, upgrade and cache removal with open readers. See [first run](../builtin-first-run.md) and [packaging](../../windows/backend/README.md).
- [ ] macOS — test direct and remote playback, Unicode paths, permissions, app packaging, source switching and restart.
- [ ] All platforms — repeat with an upgraded profile containing existing server imports and recording rules. Verify settings and schedules survive. Record OS, packaging, tested integrations, skipped tests and performance results in the handoff.

## Starting a new session

> Read AGENTS.md, docs/proposals/backend-handoff.md and docs/proposals/native-iptv-catalog.md. Check the current branch and other contributors' changes. Continue with the first unfinished step, starting with the source session contract and adapter tests if still pending. Keep source lists separate and TVHeadend optional. Verify the change, update the checklist and commit only files belonging to the task. Do not push.
