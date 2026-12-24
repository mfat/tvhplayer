# Direct IPTV implementation review at a95a6b4

**Recommendation — address findings 1–4 before release.** The source picker and paged catalog separate normal browsing by source. The remaining risks concentrate in background work that writes to shared storage or resolves a recording after the selected source has changed.

Scope covers the implementation through `a95a6b4`, including the changes since `3320a36`. Paths and line numbers refer to that revision. The observations below came from reading the code and running isolated probes with temporary databases, synthetic channels and mocked downloads. This review changes documentation only. Separate work on navigation is covered in the verification notes.

## High priority

### 1. An edit during refresh can publish playlist A as playlist B

[DirectFeatures.update_source and show_settings](../../tvhplayer/direct_features.py#L505) · [DirectPlaylist.get_channels](../../tvhplayer/core/direct_playlist.py#L52) · [import_file](../../tvhplayer/core/catalog_import.py#L22)

The management page can refresh an unselected source while it is being edited. The session holds the same mutable source object that the settings dialog updates at lines 574–577. The original reader captures its fingerprint before fetching. The importer opens another catalog after the fetch and fingerprints the edited settings.

**Reproduced.** Pause after fetching A, change the source location to B while retaining its state ID, then release the refresh. The initial reader raised a TypeError while unpacking `db.info()`. Reopening B without a forced refresh returned A's name and A's playback URL. The wrong rows were already committed with B's fingerprint.

**Change and test.** Snapshot configuration at job creation. Invalidate older jobs on edit, removal and replacement. Coordinate publication per source so a superseded worker cannot overwrite a newer commit. Exercise both the thread and process import paths with controlled completion order. Check the persisted rows after closing and reopening the app.

### 2. A scheduled recording can move silently to a different stream

[Library._row](../../tvhplayer/core/library.py#L178) · [Catalog.match](../../tvhplayer/core/iptv_catalog.py#L495) · [open_stream](../../tvhplayer/direct_recordings.py#L46)

The library initializes `twins` to zero and learns about duplicates on a later reconciliation. The fallback at lines 531–534 treats a single current name and guide match as safe. The [existing twin test](../../tests/test_library.py#L77) performs an extra reload with both feeds still present.

**Reproduced.** Load Xtream IDs 1 and 2 with identical names and guide IDs. Schedule ID 1. Immediately refresh with only ID 2. Opening the recording resolved `2.ts`. With an intervening reload of both feeds, the same operation raised `NeedsChoice`. A second probe changed the Xtream server and username under the same state ID. An identically named and mapped feed on the new account also inherited the recording.

**Change and test.** Record ambiguity from the original catalog at save time and preserve it until explicit confirmation. Track the password-independent provider account with durable bindings. Require confirmation across account changes. Test the first refresh after saving, duplicate disappearance, provider replacement and password-only rotation. Assert both the state label and the stream actually opened.

### 3. A stale reconciliation can overwrite another source's saved channel

[Library.reconcile and _settle](../../tvhplayer/core/library.py#L252) · [DirectPlaylist.get_channels](../../tvhplayer/core/direct_playlist.py#L69)

The initial library read, catalog match and library write occur in separate transactions. The final updates use only the integer row ID. The channel table permits reuse of a deleted ID. The source argument is used for collision detection but does not constrain the updates.

**Reproduced.** Pause A's reconciliation after matching. Remove A's only favorite and add a favorite in B. SQLite reused row 1. Releasing A's reconciliation changed B's saved name from “Second” to “First” and replaced its key with one that did not resolve in B.

**Change and test.** Condition every write on the original source, row ID and expected key or version. Discard and retry stale matches. Include the missing and changed branches. Test the interleaving above and an explicit user remap during refresh. Avoid holding a library write lock throughout a large catalog scan.

### 4. Authenticated guides sharing a URL overwrite each other

[Request headers](../../tvhplayer/direct_features.py#L306) · [feed_key](../../tvhplayer/core/epg.py#L79) · [update_source](../../tvhplayer/core/epg_update.py#L229)

Provider guide downloads can vary by request headers. The database identifies the feed by URL alone. Refreshing the second source deletes and republishes the first source's stations and programmes for that URL.

**Reproduced.** Two simulated sources requested the same URL with distinct `X-Region` headers. Both used station ID `test`. East initially showed “East”. After refreshing West, East also showed “West”. The probe substituted the downloader and ran the real guide update function inline.

**Change and test.** Scope private feed identities to the source or an equivalent request identity. Preserve intentional sharing of public feeds. Invalidate freshness when request settings change. Refresh two accounts in each order, remove one and verify the other retains its own data. Keep raw credentials out of keys and logs.

## Medium priority

### 5. A guide refresh can swap programmes in an existing view

[GuideView and GuideBackend](../../tvhplayer/direct_features.py#L51) · [SourceGuide._bind and _events](../../tvhplayer/core/epg.py#L275) · [station replacement](../../tvhplayer/core/epg_update.py#L269)

A view keeps numeric station IDs from one database snapshot and reads programmes in a later snapshot. The refresh deletes and reinserts stations. SQLite may reuse those numbers for different stations.

**Reproduced.** Build a wanted mapping for News → Report and Sports → Football. Reimport the same guide with stations in reverse order. Querying with the retained mapping returned News → Football and Sports → Report. A fresh mapping returned the correct programmes.

**Change and test.** Resolve stable station keys and programmes in one read snapshot, or validate a guide generation and rebuild stale mappings. Cover existing views, search and now/next during refresh, including a refresh initiated by another source using a shared guide.

### 6. The recording scheduler blocks the Qt event loop

[DirectRecordings.tick and _begin](../../tvhplayer/direct_recordings.py#L214) · [free_path](../../tvhplayer/core/recorder.py#L129) · [LocalRecorder.status](../../tvhplayer/core/recorder.py#L294)

The timer calls directory creation and disk usage directly. The completion callback checks filenames and starts FFmpeg on the GUI thread. Polling also reads file metadata and can join the stderr reader for up to a second. A slow recording volume can freeze navigation and cancellation.

**Reproduced.** A Qt event-loop probe with the recording test host and a 200 ms artificial delay in the disk-space check confirmed it ran on the main thread. The 10 ms timer showed a 201.5 ms gap.

**Change and test.** Move filesystem and recorder work to an owned worker. Reserve the stream slot before dispatch. Reject results for cancelled, expired or replaced jobs and stop any late-started recorder. Repeat the timer probe with a delayed volume and cancellation during startup.

### 7. Saved-channel matching materializes every pair of duplicates

[Catalog.match](../../tvhplayer/core/iptv_catalog.py#L512) · [Library.reconcile](../../tvhplayer/core/library.py#L252)

The join appends every matching catalog row to a Python list for each saved channel. With S saved channels and N matching rows in one name/guide bucket, that retains S × N rows. This also runs on a warm open and when a recording opens a session.

**Measured.** With 1,000 distinct provider IDs and 100 favorites, matching distinct names took 0.005 s and 0.10 MiB of traced Python allocations. Giving every row the same name and guide ID took 1.91 s and 28.25 MiB. Both samples used Python allocation tracing. These comparisons measure the matching step alone.

**Change and test.** Aggregate once per distinct requested name and guide ID. Retain a count and a candidate only when unique. Look up exact keys separately. Test large duplicate buckets and cancellation, measuring memory as both inputs grow.

### 8. Guide preparation repeatedly scans group membership

[Catalog.all_channels](../../tvhplayer/core/iptv_catalog.py#L388) · [Online guide matching](../../tvhplayer/core/epg_update.py#L153)

Each 10,000-channel batch filters `member` by channel range. Its primary key starts with category and rank. The observed query plan searched members by category, then filtered by channel for every batch.

**Measured.** With one membership per row across 100 groups, the membership query across all batches used approximately 280,000, 961,000 and 3,523,000 SQLite VM instructions at 20,000, 40,000 and 80,000 rows. Counts came from a progress callback every 1,000 instructions. This cost is outside the basic import and page benchmarks.

**Change and test.** Compare a covering index on `(channel, category)` with storing the first group during import. Preserve the current first-group semantics for multi-group channels. Measure query plans, guide build time, added import time and disk use on existing and new catalogs.

## Verification and limits

- Linux, offscreen Qt. A clean archive of `a95a6b4` passed 197 tests across catalog import, library, recordings, direct window, guides and source sessions. The probes above exercise additional cases outside those tests.
- The full default suite started at `a95a6b4` in the shared checkout. **1,964 passed, 2 failed and 4 skipped.** Both failures passed individually. Three opt-in slow tests and one Windows ACL test were skipped.
- [Online guide refresh test](../../tests/test_online_guide.py#L145) uses a module-level `NOW` but [the cache](../../tvhplayer/core/epg_update.py#L217) reads real file modification times. Simulating a cache timestamp 61 seconds after `NOW` produced zero downloads at the test's deadline. A timestamp equal to `NOW` produced the expected single download. Use a controlled timestamp for both the cache and the deadline.
- [Large-list responsiveness test](../../tests/test_responsiveness.py#L1013) measured 62.1 ms against a 50 ms budget during the suite. The cause is unconfirmed. This test is separate from the recording timer probe in finding 6.
- Navigation commit `22c0fd5` landed while the review was in progress. A follow-up run during further edits had eight fake-session failures involving type mismatches. The same 12 next/previous checks passed together on a clean archive of `22c0fd5`. No later uncommitted UI edits are covered by this report.
- Windows, macOS, physical receivers, visible desktop playback and live providers were outside this run. No end-to-end competitor performance claim was tested.

Reproduce the focused test selection from the repository root in the development environment.

```sh
export QT_QPA_PLATFORM=offscreen
python -m pytest -q -rs tests/test_iptv_catalog.py tests/test_library.py \
  tests/test_direct_recordings.py tests/test_direct_window.py tests/test_catalog_import.py \
  tests/test_epg.py tests/test_online_guide.py tests/test_source_session.py tests/test_source_window.py
```
