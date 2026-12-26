# HDHomeRun as a TV source

**Status: proposed, nothing is built. Work starts only when the maintainer approves it.** Watch and record from an HDHomeRun without a Tvheadend server.

This plan takes the place of [#125](https://github.com/mfat/tvhplayer/issues/125), which is closed. Its acceptance tests are under [Tests](#tests), sorted by the steps here. Casting is [#126](https://github.com/mfat/tvhplayer/issues/126). [Where this differs](#where-this-differs-from-125) lists every departure and why.

## Goal

A user on Windows, macOS or Linux adds an HDHomeRun on their network, sees its channels, watches and records them. No server, WSL or firewall change is needed.

Tvheadend stays the choice for the guide that comes with the broadcast. Set Up Channels keeps its scan as the default there. This plan does not change it.

**Not in this plan:** choosing a tuner by hand, SiliconDust's DVR, transcoding, copy-protected channels, reading the guide from the broadcast.

**Later, if asked for:** scanning from inside the app and using several devices as one, see [Later](#later).

## What was checked

On an HDHR5-2DT with 2 tuners, firmware 20261107, on 2026-12-27:

| Checked | Result | Consequence |
|---|---|---|
| Stream while a tuner is free | Data in 0.5 to 0.8 s | HTTP is good enough. libhdhomerun is not needed. |
| Stream while none is free | HTTP 503, `X-HDHomeRun-Error: 805`, at once | The reason can be told without waiting. |
| Two channels on one frequency | Each took a tuner | Every stream counts as one tuner. |
| `status.json` | Tuners in use, channel, signal strength and quality | Says who is busy, and gives a signal reading. Not described on SiliconDust's HTTP API page, so it is optional. |
| `lineup.json` | 101 channels, 44 without `VideoCodec` | Those are probably radio. |
| SiliconDust's XMLTV guide | Accepted, but empty | It cannot be relied on. |

An earlier check found no EIT in the HTTP stream, so it has no broadcast guide.

Sources: [HTTP API](https://info.hdhomerun.com/info/http_api), [XMLTV guide](https://github.com/Silicondust/documentation/wiki/XMLTV-Guide-Data).

## Design

### A source of its own

As in #125, an HDHomeRun is a third kind of source beside playlists and TVHeadend servers. It has its own `HDHomeRunProvider`, `HDHomeRunSession` and saved entries, registered as [sources.md](../sources.md) describes, outside what only a server needs. Nothing about it is saved among the playlists.

Much of what the IPTV source does is needed here too. In order of preference:

| Part | How it is used |
|---|---|
| `Library`: favorites, own names and numbers, saved channels, planned recordings | As it is. It knows a source only by its `state_id`. |
| `core/epg.py`: the stored guide, now and next | As it is, for the same reason |
| `CatalogSnapshot`, paging, search and the channel list | As they are |
| `Catalog` (`core/iptv_catalog.py`) | Shared, with a branch for this kind's channel keys. It reads only a few fields of the entry, which the new entry has too. |
| `DirectRecordings` | Shared. `open_stream` and `_begin` look only among playlists today, and are changed to ask the source registry. |
| `DirectFeatures`: guide refresh, favorites, now and next | Shared, once it no longer takes every source for a playlist |
| `DirectSession`, `DirectPlaylist.get_channels` | Pattern to copy: open the saved list, or fetch, import and open it. Movies, portals and logins are left behind. |
| `PlaylistProvider` | Pattern to copy: `put`, `store`, `remove`, `forget` |

Copy what is short and would otherwise need exceptions for playlists. Share what holds the user's data or runs recordings, so that a fix there reaches both.

About 25 places in `tvhplayer.py`, and others in the start screen, team matches and `direct_features.py`, ask `_direct_source()` whether to show a feature. Each is looked at once: those about a saved list, favorites, the guide or recording ask for a source the app reads itself; those about a login, a file or movies stay as they are.

### Identity and address

- An entry has a local `state_id` of 32 hexadecimal digits, the device ID, the address last seen, a name, the model and the number of tuners. Its key is `hdhomerun:<state_id>`, saved in `selected_source` like any other. Entries are saved in the settings under `hdhomerun_sources`.
- The device ID is kept in upper-case hexadecimal. Discovery gives it as a number and `discover.json` as text, so both are brought to that form before devices are compared. The address is in neither the key nor the catalog's fingerprint, so the saved list outlasts a new address.
- The catalog stores `hdhomerun:v<number>` for a channel, as portals store `PORTAL_LINK`. `HDHomeRunSession.resolve` makes the address when it plays.
- A channel's key is a hash of the device ID and its `GuideNumber` as text, so `7.1` and `7.10` differ and names and addresses do not matter. `Catalog.replace` otherwise makes it from the guide ID or address, so this kind needs a branch as portals have.
- A number that now has another name may be another station. A planned recording on it asks the user instead of recording the wrong one.
- If the device does not answer at its saved address, look for its ID once, save the new address and try again. A different device at the old address is not accepted. `probe_host_device` returns a made-up device when nothing answers, so it cannot be used to confirm one.
- An earlier version of the app keeps settings it does not know, so the device should be there again after going back and forth. A test checks this, also when it was the source shown.

### Tuners

- `TunerCount` is the entry's `max_streams`. Panes and recordings count streams by source already, but only for playlists: `_streams_taken`, `direct_playback` and `stop_for_recording` are changed to use the source's key.
- `TunerCount` is the most there can be. Another program or a Tvheadend server can use the tuners too, and the app never takes one from them.
- Nothing opens a stream to try a channel. Reading the list and finding an address use no tuner.
- Recording a channel while watching it live takes a second tuner. Only recording from behind live reuses the player's buffer, and that ends when the channel is changed. On a 2-tuner device this leaves none, which is why step 6 comes before SiliconDust's guide.
- When playing fails, a worker reads `status.json` once. If every tuner is busy the message says so. The error number itself is in a header that the player is not known to pass on, and a 503 alone has several meanings. Without `status.json` the usual message is shown. The answer is dropped if the user has moved on.
- Where the app reads the stream itself, from step 6 on, the number is known: 803 the device is scanning, 804 and 805 no tuner, 806 and 807 no signal or picture, 811 protected. Only 803 to 807 are tried again, a few times.

### Network

- All requests have connect and read timeouts, a size limit, and run on workers.
- The device is reached directly, never through the HTTP proxy. `configure_session` and `stream_proxy` skip a proxy only for this computer or `no_proxy` today.
- The device's ID is checked in `discover.json` before anything else is used. Stream and lineup addresses take the path and port of the reply, and always the host that answered. Redirects to another host are refused.
- `DeviceAuth` is a credential. It is never saved or logged.

## Steps

Each step is one or more commits on `main`, with tests, and leaves the app usable. The kind is not offered in Add TV Source until step 3. Changes to shared code are commits of their own, made without changing what playlists do, and the existing tests for playlists pass unchanged.

### 0. Settle the open questions on a device

1. With every tuner in use, change the channel in one pane. Is the old tuner free before the new stream asks for one? If not, playing needs a short retry.
2. Stop a recording and start another at once: the same question for FFmpeg.
3. Does the device answer on macOS and Windows with the default firewall? macOS asks for permission to use the local network. Check whether the app's `Info.plist` needs a text for it.

**Done when** each has an answer in this file.

### 1. Find and read a device

- A fake device for the tests comes first: discovery replies, the three JSON files, a short MPEG-TS file, a count of open streams, delays and failures.
- Move discovery out of `core/hdhomerun.py` into a new `core/hdhomerun_discovery.py`. The old module imports `tuners` and is left out of the build without Tvheadend. It keeps importing the moved names, so the Windows server code does not change. The discovery tests move out of `tests/test_hdhomerun.py`, which is skipped without Tvheadend.
- New `core/hdhomerun_http.py`: `discover.json`, `lineup.json`, `status.json`, and the meaning of the error numbers.

**Done when** a fake device in the tests is found and read, also when it is slow, sends broken or huge replies, or goes away.

### 2. The source, its channels and playback

- `HDHomeRunProvider` in `source_providers.py`, and `HDHomeRunSession` in `core/hdhomerun_session.py`. Neither imports a server module.
- The session returns a `CatalogSnapshot` from the start, so the list opens offline and nothing is moved later.
- Groups are TV, Radio and Favorites.
- Copy-protected channels and those with `Subscribed: 0` are left out, and the source's page says how many.
- `resolve` makes the address, and finds a device that moved. `resolve_apart` does the same in a session that loaded no list.
- A list that is empty, broken or cut short does not replace a saved one.
- Pause, rewind and going back to live work through libmpv, as for any stream.
- Only what works is declared. At this step that is no `Capability` at all.

**Done when** a source written in the settings loads, plays, pauses, survives a new address and opens its saved list offline. Browsing opens no stream, playing opens one, and stopping closes it. It also works in the build without Tvheadend.

### 3. Add TV Source

- An **HDHomeRun** card: "Watch a TV tuner on your network." The card for antenna, cable or satellite makes clear that it is the one that needs a server.
- It lists the devices found, with a field for the address when none is. Looking for them can be cancelled and repeated.
- A device already added is shown as added. An empty lineup says to scan on the device's page and opens it. A device too old to stream over HTTP is pointed to Tvheadend.
- The source's page shows the model, address and number of tuners, and has no fields for a login or headers.

**Done when** the whole path works by keyboard, and the wording follows the rules for text users see.

### 4. Favorites, own names and the user's guide

- The places that ask `_direct_source()` are sorted as described above, and `DirectFeatures` takes either kind of source.
- Favorites, own names and numbers, hidden channels, and a source's guide address. The search for free guides works as for playlists; check it with real channel names.
- `Capability.GUIDE` is declared.

**Done when** all of them survive a refresh, a restart and a new address, and none of them reaches another source.

### 5. Recording and tuner limits

- `DirectRecordings` finds the source through the registry. Recording now and planned recordings work, also when another source is shown. `Capability.LOCAL_RECORDING` is declared.
- The busy message, in panes and recordings.
- A planned recording takes a tuner before what is being watched, as for other sources. A recording under way is never stopped for a pane.
- Two starts at once for the last tuner: one gets it. The counting is on the GUI thread already, and needs a test.
- Check that FFmpeg records MPEG-2 and H.264 video with AC-3, AAC and MP2 sound.
- Signal strength and quality in the playback information, where `status.json` has them. It is read only while that is shown. With several streams of one device, a reading is shown only if its channel is on one tuner; otherwise it is left out, not guessed.
- The user help and [sources.md](../sources.md) describe the new kind.

**Done when** two streams and a planned third behave as described on a 2-tuner device.

**This is the first version to release.**

### 6. One tuner for watching and recording a channel

- A relay in the app opens the device's stream once and gives it to libmpv and FFmpeg. It listens on this computer only, at an address that cannot be guessed.
- It opens the stream with the first reader and closes it with the last. Closing the pane leaves the recording running.
- Each reader has a limited queue. A slow one is dropped and does not hold up the other.
- `max_streams` counts the device's streams, not the readers.
- Chromecast (`Capability.CAST`) is turned on here, once it is shown to use one tuner. Until then the relay opens a stream once to tell what it is and again to play it.
- Measure the window's pauses with several HD channels at once: the bytes go through Python, which can hold up the window. If they do, the relay goes in a process of its own.

**Done when**, on 2 tuners, watching A, recording A and watching B opens exactly two streams.

### 7. SiliconDust's guide

- SiliconDust's guide is offered, off by default: "Get the guide from HDHomeRun". Turning it on sends the device's access code to SiliconDust, and the dialog says so.
- `DeviceAuth` is read from the device before each download, and only the downloader sees it. The guide is stored under a name without it.
- The next download is 20 to 28 hours later at random, as SiliconDust asks.
- An empty guide says there is none for this area. It does not replace one that has programs.
- SiliconDust's wiki says 2 days without a subscription and 14 with it. #125 says 3. Check before any text states a number.

**Needs a tester** where the guide has data. How its channels match the lineup is not known, since the reply here was empty. Without a tester, leave SiliconDust's guide out.

## Later

- **Scanning in the app.** It replaces the device's channel list for everyone who uses it and takes its tuners. SiliconDust's HTTP API page does not describe how to start or stop one. The device's own page does it, followed by a refresh here.
- **Several devices as one.** Two devices can give one number to different stations, so the user would have to confirm each pair. Until someone needs it, each device is a source of its own.

## Tests

A local fake device serves discovery replies, the three JSON files and a short MPEG-TS file. It counts open streams, and can be slow, busy, moved, restarted or gone. No test uses a real device or an outside service. Order is set with events and controlled clocks, not by waiting.

A step is done when its tests pass, besides what it says itself.

### Step 1: find and read a device

- [ ] Discovery with no device, one and several, on several network interfaces, with duplicate replies, invalid packets and blocked broadcasts
- [ ] Discovery that times out, is cancelled, is repeated, or ends after its window was closed
- [ ] An address typed by hand: a device, another kind of device, nothing there
- [ ] The lineup empty, malformed, cut short and too large
- [ ] The Windows server's discovery still works with the moved code

### Step 2: the source, its channels and playback

- [ ] Browsing opens no stream, playing opens one, and stopping closes it
- [ ] Pause, seek, return to live and reconnect, also when the source is no longer the one shown
- [ ] Protected and unsubscribed channels, and radio
- [ ] Two devices with the same channel number, and `7.1` beside `7.10`
- [ ] A changed address, another device at the old one, and a device that is gone
- [ ] A late reply after the source was switched, changed or removed
- [ ] A cancelled import and a failed refresh leave the saved list as it was
- [ ] A channel removed from the lineup while it plays

### Step 3: Add TV Source

- [ ] Adding, editing and removing by keyboard, and a device that was added before
- [ ] The choice of source survives a restart, and opening the settings in an earlier version and back

### Step 4: favorites, own names and the user's guide

- [ ] Rename and favorite a channel while the list is refreshed
- [ ] Favorites, names, numbers and hidden channels survive a restart offline and a new address
- [ ] A channel number used again for another station asks the user
- [ ] A failed guide update keeps the last good guide, and live TV works without one

### Step 5: recording and tuner limits

On a fake device with two tuners:

- [ ] A and B play together. C fails cleanly while both are in use, and starts once one is closed.
- [ ] Two starts at once for the last tuner: one gets it
- [ ] Another program has a tuner, or all of them
- [ ] `status.json` missing, or without some of its fields
- [ ] The device restarts while it plays and while it records
- [ ] Channels changed again and again, also while the status is read
- [ ] Planned recordings that overlap, the app restarted during one, and one cancelled while its address is looked for
- [ ] A recording keeps its source when the user shows another
- [ ] A recording that finds no tuner says so and leaves what plays alone

### Step 6: one tuner for a channel

- [ ] Watch A, record A and watch B: exactly two streams
- [ ] Close A's pane: its recording goes on. Stop the recording: one tuner is freed.
- [ ] Two readers that open a channel at the same moment share one stream
- [ ] The first reader fails to open, a slow reader, repeated reconnects, and quitting
- [ ] Casting: the list in #126

### Step 7: SiliconDust's guide

- [ ] The access code changes between two downloads
- [ ] The access code and the address with it are in no setting, saved file, log or error message
- [ ] An empty guide, a failed one and a cancelled one keep what was there

### Later: scanning and several devices

Only if these are built:

- [ ] A second device takes over when the first is busy or gone, and never with a station the user did not confirm
- [ ] A scan during a recording, and one that fails or is interrupted, keep the list from before

### Every step

- [ ] The full suite, with `tests/test_import_boundary.py` and `tests/test_smaller_builds.py` in it. The first is extended to play from an HDHomeRun without loading any server module.
- [ ] Existing playlists, remote TVHeadend servers and tuner setup in the built-in server work as before
- [ ] Linux and Windows in CI, and the macOS run by hand for discovery
- [ ] Tried on a real device on Linux with the Flatpak, on Windows without WSL, and on macOS. Results are written down with model, firmware and system, and what was not tried.

## Risks

| Risk | Answer |
|---|---|
| Users expect a guide and see none | Say so when the source is added, and offer the XMLTV address there |
| A built-in Tvheadend uses the same tuners | The busy message. Neither takes a tuner from the other. |
| Playlists break when shared code changes | Such changes come alone, before what needs them, with the playlist tests unchanged |
| Discovery is blocked by a firewall | The search that asks each address, then the address field |
| Models differ: ATSC 3.0 and CableCARD were not tested | Ask for testers before calling them supported |

## Where this differs from #125

| #125 | Here | Why |
|---|---|---|
| A whole list first, SQLite in phase 2 | The SQLite catalog from the start | `Catalog` needs only a small branch, and nothing is moved later |
| Planned recordings in phase 3 | In the first release, step 5 | Recording now and planned recordings share one path in the app |
| Sharing one stream in phase 4 | Step 6, right after the first release | Watching and recording one channel uses up a 2-tuner device |
| Error numbers from the player's response | `status.json` after a failure, until the relay reads them | It tells "all tuners busy" without them |
| Status polled for each device in use | Read while signal is shown, and once after a failure | Fewer requests, and nothing to stop |
| SiliconDust's guide in phase 2 | Last, and only with a tester | The reply was empty on the device tested |
| Scanning and pooling in phase 4 | Later, if asked for | See [Later](#later) |

The code links in #125 are to an older revision, so its line numbers no longer match.

## Decisions needed

1. **Radio channels:** shown in their own group (proposed), or left out?
2. **First release:** steps 1 to 5 (proposed), or already after step 3, with live TV only?
3. **SiliconDust's guide:** wait for a tester in a covered area (proposed), or leave it out for good?

Decided on 2026-12-27: a source of its own, not a type of the playlist source.
