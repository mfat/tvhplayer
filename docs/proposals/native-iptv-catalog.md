# Backend ownership and native IPTV catalog

## Decisions

**Each backend owns its sources. Show one selected source at a time.** The picker may offer several destinations. There is no unified channel list, global search, automatic cross-provider deduplication or fallback to a different backend. “All channels” means every channel in the current selection. The same provider can be configured independently in two destinations.

| Destination | What the selection represents | What owns the data |
|---|---|---|
| Direct IPTV | One M3U playlist or Xtream Codes live account | TVHplayer owns the source settings and a disposable SQLite catalog for that source. A local file or HTTP(S) playlist can supply HTTP(S) streams. |
| TVHeadend | One remote or explicitly enabled built-in server | That server owns its tuner inputs, imported playlists, channels, guide and DVR. Respect the server's own channel lineup. HTTP and HTSP are transports for this backend. |
| Future backend | One of its own selectable sources | Supply its own discovery, settings, channel access, stream resolution and supported actions. Reuse the player and presentation code where possible. |

A fresh installation can open a playlist with no server. Connecting to a remote server is independent of the local server. Only explicit built-in server setup may initiate Windows WSL installation or repair. Preserve existing server connections, imports, guide mappings, schedules and recordings. A direct playlist must never silently become a TVHeadend network.

## Contributor guide

Start with the [implementation handoff and remaining checklist](backend-handoff.md) for the next commit, dependencies, test baseline and platform checks.

Read the repository's [engineering rules](../../AGENTS.md) first. Pick one deliverable below and identify its state owner, consumers and failure path before editing. Search by symbol, since line numbers change. Keep changes to the shared window small and coordinate them with other contributors. Preserve unrelated work and commit the verified task files separately. Update this page when a decision, milestone or measurement changes.

### Current implementation map

Paths below are relative to `tvhplayer/`.

| Trace this operation | Start here | Contract to preserve |
|---|---|---|
| Add or update a source | `add_source.py`, `source_form.py` → `SourceForm.read`, `core/playlist_source.py` → `find_source` | Resolve duplicates within the destination. Re-entering the same Xtream base and username with a new password retains the saved source ID. TVHeadend imports use `playlist_dialogs.py`. |
| Select or remove | `tvhplayer.py` → `_fill_source_picker`, `_source_changed`, `_save_direct_selection`, `_remove_direct_playlist` | `direct_playlists` stores direct settings, `direct_groups` stores group choices by state ID. `playlists` belongs to server imports. Removal clears only the selected cache and preserves the original file. |
| Fetch and publish | `tvhplayer.py` → `fetch_channels`, `ChannelFetch`, `_channels_prepared` | A worker loads a `core/source_session.py` session: `DirectSession` over `DirectPlaylist`, or `ServerSession` (`core/server_session.py`) over `create_backend`. A direct selection uses `direct:<state_id>` as a routing key. Never send it to a network client. |
| Import or refresh | `core/playlist.py` → `fetch_source`, `read_source`, `core/catalog_import.py` → `run_import`, `core/iptv_catalog.py` → `Catalog.replace` | Complete downloads before opening the write transaction. Generate rows incrementally. F5 requests a refresh. Reopen a matching committed cache offline. |
| Browse and search | `channel_view.py` → `ChannelTableModel.set_catalog`, `catalog_view.py` → `CatalogPages`, `CatalogGroups` | The model sees a bounded set of rows. Cancel superseded filters, discard stale pages and close the reader on detachment. Keep large lists out of the eager server model. |
| Play and resume | `tvhplayer.py` → `_play_last_channel`, `_resolve_stream`, `_remember_channel`, `Catalog.locate`, `Catalog.stream` | Check the last selection's server key and source-scoped channel UUID. Resolve playback in a worker. Reject obsolete revisions, stopped playback and replies for a previous selection. |
| Built-in server setup | `builtin_supervisor.py`, `windows_backend_setup.py`, [Windows packaging](../../windows/backend/README.md) | Keep WSL prerequisites, setup consent and server lifecycle local to the built-in option. Exercise remote and direct startup without that option. |

### Work plan

The direct playback path, per-source paging, indexed search and optional first-run server setup are implemented. This revision adds stable direct Xtream keys, offline cache conversion and batched entry conversion. The following items are proposed work. They can be taken independently where their prerequisites allow.

| Work item | Scope and dependencies | Done when |
|---|---|---|
| 1. Backend capabilities (finished) | Start with `ChannelFetch`, source selection and action enablement. Extract a small interface for source identity, cancellable channel loading, stream resolution and close. Expose guide, DVR, casting and administration as optional capabilities. Keep server-specific operations on the TVHeadend adapter. | Direct and server sources can switch rapidly, including while loading or resolving playback. Unsupported actions stay unavailable and a fake backend can supply a page and play without server setup. Existing HTTP and HTSP tests pass. |
| 2. Large imports and searches (finished) | Independent of item 1. Profile decoded Xtream JSON, M3U input buffering, short queries, sparse groups and custom sorting. Measure memory and timer gaps before choosing a parser or process change. | Report repeatable results at the sizes below. Include concurrent readers, cancellation, disk exhaustion and empty or malformed replies. Retain the previous committed revision on failure. |
| 3. Durable channel choices (finished) | Define a separate local store scoped to backend and source. Create records only for saved or customized channels. Handle rotating M3U links and reused provider IDs explicitly. | Reordering, missing feeds and ambiguous matches cannot silently retarget a choice. A cache rebuild retains user data. An untouched million-row source needs no per-channel preference records. |
| 4. Native guide (finished) | Use item 1 for UI availability and item 3 for guide overrides. Add a separate XMLTV cache indexed by source, guide ID and time. Request bounded time windows. | Test repeated guide IDs, time zones, missing data, slow updates and source changes. The server guide continues to work independently. |
| 5. Native recording (finished) | Requires explicit recording capabilities and durable channel references. Resolve current credentials at start, enforce provider connection limits and define cancellation, restart and output recovery. Keep server DVR jobs under server ownership. | Test conflicts, unavailable streams, shutdown, failed writes and source removal with temporary files and local fixtures. Enable controls only after the implementation is verified. |
| 6. Release checks | Run alongside each milestone. Exercise a clean profile and an upgraded profile on Linux, Windows and macOS. | Direct startup and remote use never request WSL. Explicit built-in setup still works on supported builds. Verify switching, playback, removal with an open reader, keyboard navigation and packaging on each applicable platform. |

If backup feeds are added later, keep them explicitly assigned within the selected source. Never infer a relationship from equal names or guide IDs across sources.

## Local comparison

| Checkout inspected | Relevant code | Design implication |
|---|---|---|
| Hypnotix ac4928f | usr/lib/hypnotix/common.py and hypnotix.py, on_search | Provider and group lists hold channel objects. A substring search walks the provider list. Avoid that walk for every keystroke. |
| dopeIPTV 4e330c2 | dopeiptv/ui/channel_list.py, ChannelListModel and ui/main_window.py, _search_filter | A delegate paints rows efficiently. Filtering still creates a Python list. Keep the delegate and move selection of rows off the GUI thread. |
| IPTVnator cb9293dd8 | libs/shared/database/src/lib/m3u-search-index-table.ts and apps/electron-backend/src/app/database/operations/m3u-search-index.operations.ts | Electron already uses trigram FTS over playlist row ranges and a document fallback. Aim for fast first paint, paging and refresh as well as search. Avoid storing a serialized channel in the search index. |
| [Headendarr 0e88a76](headendarr-catalog-review.md) | backend/models.py, backend/playlists.py and backend/channel_suggestions.py | Keep provider stream IDs separate from guide mappings and credentials. Consider prioritized feeds within one source. Keep suggestion matching off the refresh path. |

TVHplayer's ChannelFetch prepares metadata off-thread but ChannelTableModel.set_channels builds several O(N) Python collections. Its _filtered visits every position and _apply_channel_filter also builds a group set. Loading a large provider into that model on every launch would forfeit much of the value of a database.

## Storage and ownership

* The source's random state ID names the catalog under a private local profile directory. Never use the provider's name or URL as a path. Treat database, journal and backups as credentials. Store a fingerprint of the source configuration so changed credentials cannot silently reuse old streams.
* Dense integer row IDs follow playlist order. Index a stable per-source identity separately. Read the stream table only when needed for playback. Keep account headers on the source and entry-specific M3U headers with the stream. Store guide ID, display name, major/minor number and logo in the channel table. Use a separate group membership ordered by dense rank for random jumps even in a sparse group. Group counts come from the import.
* Use a contentless FTS5 trigram index over folded names and numbers, keyed by channel row ID. Escape literal queries. Short queries and builds without trigram support use cancellable substring matching. A bounded page is the unit of delivery. Browse by rank and continue searches by the last row ID. Avoid deep OFFSET and avoid counting all matches before showing the first page.
* One refresh worker per source owns its writer. One read connection per worker, local files only. Build the replacement inside a WAL transaction. Cancellation, a failed fetch, an empty replacement, disk exhaustion or an exception roll it back. Commit metadata, groups, streams and search together. Readers see one committed revision. Never retain a read transaction across UI events. Budget disk for the old database and a full replacement WAL. No cross-source write lock.
* The window owns the request generation. Cancel superseded work, check cancellation during input, insertion and long SQL, and reject stale replies after source changes, removal or shutdown. Progress is rows processed until commit. Only commit makes a revision available. UI readiness follows delivery of its first page.
* The Qt model caches up to 12 pages of 100 rows, plus a reference to the first page. It coalesces pending page requests. The reader owns a temporary table of integer positions for custom sorting and filtering. The initial page of an unsorted search can be displayed while the full result is still being counted. Selection and stream lookup carry the source, revision and channel key.

## Identity and cache compatibility

The channel UUID consists of the source state ID and the hex-encoded channel identity. The source fingerprint covers configuration, including credentials and headers. A changed fingerprint requires a successful refresh. The revision identifies an individual commit and protects readers from late work. Neither a row number nor a revision is a durable channel key.

* **Direct M3U, cache v1.** Use a unique guide ID when available and the full address otherwise. A repeated ID adds an address digest and occurrence number. Keep opaque URLs and per-entry headers intact. Rotating URLs and changes in guide ID uniqueness remain unresolved for durable bindings.
* **Direct Xtream, cache v2.** Hash the normalized base, username and encoded provider stream ID. The password, guide ID, display name, extension and list order can change independently. Store only the encoded ID and extension in `stream.address`. Construct the live URL using the current validated source and apply its headers when playback resolves. This keeps rendered account credentials out of stream addresses. Settings, supplied metadata, historical backups and old journal pages still require protection.
* **Ambiguity.** Repeated Xtream IDs get distinct keys for browsing and manual playback. Skip automatic restoration for these rows. A provider recycling a unique ID for an unrelated station cannot be detected from the ID alone. Resolve that risk before enabling unattended recording.
* **Upgrade.** For a matching v1 Xtream cache, `Catalog.upgrade_xc` rewrites addresses and keys in batches inside one transaction, reuses the existing groups and search index, then publishes a new revision. A requested refresh can replace v1 directly. `legacy_selection` translates at most the one saved v1 key when the account and old ID match unambiguously. A duplicate or missing new ID cannot resolve that translation. Cancellation rolls back the conversion. The TVHeadend importer still receives fully rendered URLs via `load_xtream`.

## Verification for contributors

Run in the repository's development environment with the test dependencies installed. These shell examples use Linux offscreen Qt. On other platforms set the equivalent environment variable for the test process.

```sh
export QT_QPA_PLATFORM=offscreen
python -m pytest -q tests/test_iptv_catalog.py tests/test_playlist.py
python -m pytest -q tests/test_pyqt6_ui.py -k 'direct or native_page_cache'
python -m pytest -q tests
python -m pytest -q tests --run-slow  # includes local integrations when available
python -m benchmarks.iptv_qt 400000 --xc
git diff --check
```

Run the slow TVHeadend playback checks separately from performance probes. Add regression cases for the affected paths, including a superseded request, shutdown and a failed retry. Use temporary profiles, local fixtures and mocked accounts. Record skipped checks and actual platforms. For backend changes, switch between two direct sources and a server with identical channel names and guide IDs. Check that the visible rows, group selection, playback target and late results stay with their owner.

## Acceptance criteria

Use reproducible generated data at 60,000, 400,000 and one million channels, including multiple groups, duplicate IDs, multilingual names, tokenized URLs and sparse matches. Measure import separately from reopening. Target warm p95 below 10 ms for a random 100-row page and below 50 ms for the first 100 indexed search hits. Track disk size, reader latency during refresh, cancellation and GUI timer gaps independently. Compare like-for-like against the same input and semantics. An isolated query benchmark cannot establish that one whole application is faster than another.

## Measurements

Linux, CPython 3.14, SQLite 3.46.1 with FTS5, temporary files on the local home filesystem. Reopens used the OS cache. The import starts at generated provider entries and includes index creation and close. The SQLite file size excludes transient WAL and scratch files.

| Channels | Import | File | Reopen + 100 | Random 100 | Group page | Common search | Selective search | Python name scan |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 60,000 | 2.85 s | 18.3 MiB | 1.87 ms | 1.13 ms | 0.70 ms | 1.32 ms | 0.40 ms | 19.10 ms |
| 400,000 | 25.00 s | 122.5 MiB | 2.12 ms | 1.10 ms | 1.20 ms | 1.27 ms | 0.82 ms | 85.20 ms |
| 1,000,000 | 66.93 s | 309.5 MiB | 2.38 ms | 1.50 ms | 1.46 ms | 1.07 ms | 3.00 ms | 457.15 ms |

All latency columns report p95. The last column times a case-insensitive substring scan of resident names on the same selective numeric probes. The database also checks channel numbers and constructs channel objects. These are algorithm measurements. The four competitor applications were inspected locally and were not timed end to end.

The separate offscreen Qt probe included reading and parsing a generated 400,000-channel M3U. It took 29.72 seconds to import. The 10 ms event-loop timer saw 22.60 ms p95 and 32.96 ms worst spacing. A burst of four queries reached the final unique result in 6.95 ms. This probe uses a table with no player or network activity. Responsiveness and storage on Windows and macOS still need measurement.

Run from the repository root with a temporary directory on the filesystem under test.

```sh
TMPDIR="$HOME/.cache" python -m benchmarks.iptv_catalog
QT_QPA_PLATFORM=offscreen TMPDIR="$HOME/.cache" python -m benchmarks.iptv_qt 400000
```

### Direct Xtream checks

The [Headendarr review](headendarr-catalog-review.md) describes the synthetic password rotation experiment. Repeating it on v2 preserved all 60,000 channel keys, including 45,000 streams with shared or absent guide IDs. Zero cached stream addresses contained the active test password. Resolving a stream after each import used the correct password.

Run `python -m benchmarks.iptv_qt 1000000 --xc` under offscreen Qt. These Linux observations start from a synthetic decoded provider response with 1,024 groups. They include conversion, indexing and first-page delivery. Network access, JSON decoding and fixture generation are excluded. The last query in a four-query burst selects one channel. The timer interval is 10 ms.

| Streams | Import | Final result | Timer p95 | Longest gap |
|---:|---:|---:|---:|---:|
| 60,000 | 2.35 s | 5.39 ms | 20.49 ms | 40.24 ms |
| 400,000 | 17.58 s | 5.50 ms | 20.21 ms | 71.68 ms |
| 1,000,000 | 44.74 s | 8.20 ms | 19.64 ms | 444.61 ms |

These samples were collected during other tests. Treat them as diagnostics. At 400,000 rows, a separate trace of Python garbage collection showed a worst timer gap of 140.92 ms when the loader eagerly created a second list of entries. Converting entries in batches reduced it to 73.37 ms in the corresponding trace. The full decoded response is still resident.

Repeating the million-stream probe separately from the suite took 49.78 s. The final result arrived in 6.70 ms, timer p95 was 20.27 ms and the worst gap was 131.96 ms. Peak process RSS reached 521 MiB including the fixture. Python garbage collections during entry conversion lasted up to 119 ms. These pauses remain visible despite fast paging. Reproduce them and measure actual JSON decoding before choosing an incremental parser or a separate import process. The direct M3U reader also buffers its input up to the existing 256 MiB limit.

## Controlled search comparison

Run `python -m benchmarks.iptv_search 60000`. This is an isolated comparison against a second SQLite database inspired by IPTVnator's trigram layout. Both stores receive identical synthetic names and queries, and the benchmark checks the ordered names returned before timing. The control reads a serialized channel from its index. The catalog reads a normalized display row. Both return up to 100 names. Playlist visibility checks, ranking, provider I/O and rendering are excluded.

| Query | Document index p95 | Native catalog p95 |
|---|---:|---:|
| 100 selective probes | 0.63 ms | 0.42 ms |
| 102 common probes | 2.17 ms | 1.23 ms |

The advantage here applies to this data and these queries. The control has different searchable fields and no application logic. A full comparison needs identical real playlists and the actual applications running on the same machine.
