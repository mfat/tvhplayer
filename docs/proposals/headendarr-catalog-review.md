# Headendarr and the native IPTV catalog

Reviewed local Headendarr `0e88a76` against TVHplayer `07c39a8`. Keep the [per-source SQLite catalog](native-iptv-catalog.md) for direct playback. **Preserve Xtream stream IDs before building saved channel features.** A password change can currently break the link to a previously selected channel.

**Follow-up.** The findings below describe the reviewed revision. The [current design and contributor plan](native-iptv-catalog.md) supersedes the recommendations. Direct Xtream keys now survive the password experiment. Any future feed bindings must stay within the selected source.

## What broke in TVHplayer

I refreshed the same direct source twice on Linux with 60,000 synthetic Xtream streams. Only the password changed. Every stream retained its provider ID, name, guide mapping and position.

| Guide mapping | Streams | Channel keys changed |
|---|---:|---:|
| Unique | 15,000 | 0 |
| Missing | 15,000 | 15,000 |
| Shared by two feeds | 30,000 | 30,000 |

The distribution was chosen to exercise all three cases. It does not estimate how often real providers reuse IDs. All 60,000 stream addresses contained the current fixture password on each import.

TVHplayer's `tvhplayer/core/playlist.py:239-292` puts the provider stream ID and credentials in the playback URL. Only the guide ID survives as a separate identifier. In `tvhplayer/core/iptv_catalog.py:121-195` the address determines the key for a missing guide ID and disambiguates repeated IDs. Changing the password therefore changes those keys. The last-channel lookup in `tvhplayer/core/direct_playlist.py:39-56` depends on the old key still resolving.

To reproduce, use a temporary catalog and one fixed source state ID. Mock `_xtream_json` to return an authenticated account, empty categories and streams numbered 1 through 60,000. Give each stream a distinct name. For ID modulo four, use a unique guide ID for 0, an empty one for 1 and a shared ID based on integer division by four for 2 and 3. Call `DirectPlaylist.get_channels` with refresh enabled for each password, walk all `Catalog.page` results and compare UUIDs by name. Count addresses containing each active password in the stream table. The test blocked HTTP requests.

## What to take from Headendarr

**Separate provider identity from playback.** Headendarr stores `xc_stream_id`, category, guide and archive fields separately. The imported URL contains account placeholders. An account supplies credentials when the application resolves a URL, including for some list responses. See `backend/models.py:199-228` and `backend/playlists.py:277-293`, `backend/playlists.py:404-480` and `backend/playlists.py:1454-1488`.

For direct Xtream sources, save the provider stream ID and extension and build the address at playback using the current validated account. Scope the ID to the saved source. Keep the existing source fingerprint and revision checks so stale requests cannot play against a different account. Preserve M3U headers, opaque URLs and the existing TVHeadend import path. If multiple feeds claim one ID, keep them visible and require an unambiguous match before restoring a saved binding.

**Separate user choices from imported rows.** Headendarr's `Channel` owns guide mapping, number, tags and recording rules. Its `ChannelSource` rows carry priority, playlist/account references, stream details and health observations. See `backend/models.py:458-493` and `backend/models.py:523-552`.

Create durable records only for channels the user saves, customizes, combines or schedules. Give each one a local ID and ordered bindings to pairs of source ID and stream key. Keep guide overrides and recording rules on the durable channel. A missing feed should leave the binding recoverable. A million imported streams should require zero user records until the user makes a choice.

## Where scale changes the design

| Headendarr source path | Implication for TVHplayer |
|---|---|
| `backend/playlists.py:926-980` reads and parses the complete M3U, builds a list and replaces rows in one transaction. The Xtream path at `backend/playlists.py:366-480` accepts a list, deduplicates in memory and can commit the deletion with no valid replacements. | Keep atomic publication and rollback on empty input. TVHplayer batches 1,000 entries per database write, but its Xtream loader still builds the full entry list. Measure peak memory from response decoding through commit. |
| `backend/api/routes_playlists.py:231-253` exposes a filtered stream list. `backend/playlists.py:1201-1323` filters by substring, groups matches by playlist and URL, counts results and sorts before optional offset pagination. | Use rank or cursor paging for the default list. Preserve aliases and group memberships. Make distinct-URL views optional and keep a full result count off the path to first paint. |
| `backend/channels.py:1788-1807` narrows lookups by playlist and URL hash, verifies the URL, then can fall back to a playlist-wide name map. | Use indexed exact lookup. A shared name alone cannot distinguish regional feeds or quality variants. |
| `backend/playlists.py:983-1104` calls suggestions after live import. `backend/channel_suggestions.py:113-220` loads streams and curated channels, then visits each stream for each channel. Region checks reduce scoring work. The five-result limit applies after sorting. | With 1,000 curated channels and one million streams the loop visits one billion pairs. Generate candidates from indexed IDs or search terms, cap the candidates before scoring and cancel outdated work on refresh. Make suggestions independent of catalog readiness. |

The pair count is calculated from the loop structure. Headendarr configures PostgreSQL in `backend/config.py:539-553`. This was a source review and a TVHplayer identity experiment. No Headendarr server or comparative throughput benchmark was run.

## Next acceptance checks

1. Repeat the password experiment with unchanged provider IDs and require zero key changes and zero rendered Xtream passwords in cached stream addresses. Verify playback uses the new credentials. Check that old saved keys migrate only on an unambiguous match.
2. Exercise reordered streams, guide edits, duplicate and reused provider IDs, account replacement, missing feeds and a cancelled refresh. Never silently redirect a saved recording to a different feed.
3. At one million streams, measure peak memory, time to first page, deep group jumps, search latency and GUI timer gaps during refresh. Run the same workload with suggestions enabled and disabled. Use the same duplicate semantics and hardware for any head-to-head claims.
