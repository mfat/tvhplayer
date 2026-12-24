# Native IPTV channel catalog

## Decision

Use a disposable SQLite catalog per native source. Keep saved accounts, preferences and future favorite, recording and guide assignments outside the replaceable catalog. A unified list can concatenate sources in user order by summing their row counts. A channel belongs to one source even when two providers use the same guide ID. Leave TVHeadend's HTTP, HTSP, configuration and DVR paths unchanged.

## Local comparison

| Checkout inspected | Relevant code | Design implication |
|---|---|---|
| Hypnotix ac4928f | usr/lib/hypnotix/common.py and hypnotix.py, on_search | Provider and group lists hold channel objects. A substring search walks the provider list. Avoid that walk for every keystroke. |
| dopeIPTV 4e330c2 | dopeiptv/ui/channel_list.py, ChannelListModel and ui/main_window.py, _search_filter | A delegate paints rows efficiently. Filtering still creates a Python list. Keep the delegate and move selection of rows off the GUI thread. |
| IPTVnator cb9293dd8 | libs/shared/database/src/lib/m3u-search-index-table.ts and apps/electron-backend/src/app/database/operations/m3u-search-index.operations.ts | Electron already uses trigram FTS over playlist row ranges and a document fallback. Aim for fast first paint, paging and refresh as well as search. Avoid storing a serialized channel in the search index. |
| [Headendarr 0e88a76](headendarr-catalog-review.md) | backend/models.py, backend/playlists.py and backend/channel_suggestions.py | Keep provider stream IDs separate from guide mappings and credentials. Let a saved channel refer to multiple prioritized feeds. Keep suggestion matching off the refresh path. |

TVHplayer's ChannelFetch prepares metadata off-thread but ChannelTableModel.set_channels builds several O(N) Python collections. Its _filtered visits every position and _apply_channel_filter also builds a group set. Loading a large provider into that model on every launch would forfeit much of the value of a database.

## Storage and ownership

* The source's random state ID names the catalog under a private local profile directory. Never use the provider's name or URL as a path. Treat database, journal and backups as credentials. Store a fingerprint of the source configuration so changed credentials cannot silently reuse old streams.
* Dense integer row IDs follow playlist order. Index a stable per-source identity separately. Read stream addresses and request headers from a separate table only when needed for playback. Store guide ID, display name, major/minor number and logo in the channel table. Use a separate group membership ordered by dense rank for random jumps even in a sparse group. Group counts come from the import.
* Use a contentless FTS5 trigram index over folded names and numbers, keyed by channel row ID. Escape literal queries. Short queries and builds without trigram support use cancellable substring matching. A bounded page is the unit of delivery. Browse by rank and continue searches by the last row ID. Avoid deep OFFSET and avoid counting all matches before showing the first page.
* One refresh worker per source owns its writer. One read connection per worker, local files only. Build the replacement inside a WAL transaction. Cancellation, a failed fetch, an empty replacement, disk exhaustion or an exception roll it back. Commit metadata, groups, streams and search together. Readers see one committed revision. Never retain a read transaction across UI events. Budget disk for the old database and a full replacement WAL. No cross-source write lock.
* The window owns the request generation. Cancel superseded work, check cancellation during input, insertion and long SQL, and reject stale replies after source changes, removal or shutdown. Progress is rows processed until commit. Only commit makes a revision available. UI readiness follows delivery of its first page.
* The Qt model caches up to 12 pages of 100 rows, plus a reference to the first page. It coalesces pending page requests. The reader owns a temporary table of integer positions for custom sorting and filtering. The initial page of an unsorted search can be displayed while the full result is still being counted. Selection and stream lookup carry the source, revision and channel key.
* The guide ID determines the channel key when unique, otherwise the address disambiguates it. Exact copies receive occurrence numbers. Without a guide ID, the address is the identity. URL rotation on those channels or a change in guide ID uniqueness can break saved channel links. Resolve ambiguous matches explicitly before adding persistent favorites and schedules.

## Acceptance criteria

Use reproducible generated data at 60,000, 400,000 and one million channels, including multiple groups, duplicate IDs, multilingual names, tokenized URLs and sparse matches. Measure import separately from reopening. Target warm p95 below 10 ms for a random 100-row page and below 50 ms for the first 100 indexed search hits. Track disk size, reader latency during refresh, cancellation and GUI timer gaps independently. Compare like-for-like against the same input and semantics. An isolated query benchmark cannot establish that one whole application is faster than another.

## Measurements

Linux, CPython 3.14, SQLite 3.46.1 with FTS5, temporary files on the local home filesystem. Reopens used the OS cache. The import starts at generated provider entries and includes index creation and close. The SQLite file size excludes transient WAL and scratch files.

| Channels | Import | File | Reopen + 100 | Random 100 | Group page | Common search | Selective search | Python name scan |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 60,000 | 2.85 s | 18.3 MiB | 1.87 ms | 1.13 ms | 0.70 ms | 1.32 ms | 0.40 ms | 19.10 ms |
| 400,000 | 25.00 s | 122.5 MiB | 2.12 ms | 1.10 ms | 1.20 ms | 1.27 ms | 0.82 ms | 85.20 ms |
| 1,000,000 | 66.93 s | 309.5 MiB | 2.38 ms | 1.50 ms | 1.46 ms | 1.07 ms | 3.00 ms | 457.15 ms |

All latency columns report p95. The last column times a case-insensitive substring scan of resident names on the same selective numeric probes. The database also checks channel numbers and constructs channel objects. These are algorithm measurements. The three competitor applications were inspected locally and were not timed end to end.

The separate offscreen Qt probe included reading and parsing a generated 400,000-channel M3U. It took 29.72 seconds to import. The 10 ms event-loop timer saw 22.60 ms p95 and 32.96 ms worst spacing. A burst of four queries reached the final unique result in 6.95 ms. This probe uses a table with no player or network activity. Responsiveness and storage on Windows and macOS still need measurement.

Run from the repository root with a temporary directory on the filesystem under test.

```sh
TMPDIR="$HOME/.cache" python -m benchmarks.iptv_catalog
QT_QPA_PLATFORM=offscreen TMPDIR="$HOME/.cache" python -m benchmarks.iptv_qt 400000
```

## Next gates

1. Profile initial ingestion and repeated refreshes on realistic provider data. The direct M3U reader retains the input bytes up to the existing 256 MiB limit and streams parsed rows in batches. Xtream Codes still decodes the provider response in memory. Test peak RSS and disk headroom before raising input limits.
2. Benchmark one- and two-character searches, very large individual groups and custom sorts separately. They may scan the relevant rows. Standardize the same multilingual search and visibility rules before running a peer comparison against IPTVnator.
3. The first integration uses the source picker. For a unified list, aggregate revision-stamped pages from separate sources. Keep native XMLTV events separately indexed by guide ID and time. Store user choices and recording schedules in durable storage outside the rebuildable catalog.

## Controlled search comparison

Run `python -m benchmarks.iptv_search 60000`. This is an isolated comparison against a second SQLite database inspired by IPTVnator's trigram layout. Both stores receive identical synthetic names and queries, and the benchmark checks the ordered names returned before timing. The control reads a serialized channel from its index. The catalog reads a normalized display row. Both return up to 100 names. Playlist visibility checks, ranking, provider I/O and rendering are excluded.

| Query | Document index p95 | Native catalog p95 |
|---|---:|---:|
| 100 selective probes | 0.63 ms | 0.42 ms |
| 102 common probes | 2.17 ms | 1.23 ms |

The advantage here applies to this data and these queries. The control has different searchable fields and no application logic. A full comparison needs identical real playlists and the actual applications running on the same machine.
