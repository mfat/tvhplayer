# HDHomeRun as a TV source

**Status: proposed, nothing is built.** Watch and record from an HDHomeRun without a Tvheadend server.

## Goal

A user on Windows, macOS or Linux adds an HDHomeRun on their network, sees its channels, watches and records them. No server, WSL or firewall change is needed.

Tvheadend stays the choice for the guide that comes with the broadcast. Set Up Channels keeps its scan as the default there. This plan does not change it.

**Not in this plan:** scanning for channels (the device's own web page does it), choosing a tuner by hand, SiliconDust's DVR, transcoding, copy-protected channels, reading the guide from the broadcast.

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

### A type beside Xtream and Stalker, not a new provider

Add `hdhomerun` to `SOURCE_TYPES` in `core/playlist_source.py`. `PlaylistProvider` and `DirectSession` then serve it.

[sources.md](../sources.md) describes a separate `SourceProvider` for a new kind. That fits a source which only plays. Recording, the guide, favorites and stream limits all work on `PlaylistSource` entries (`direct_recordings.py`, `direct_features.py`), so a separate provider would need a second copy of each. Stalker portals are the precedent: not a playlist, but the same catalog and features.

### Identity and address

- `location` is `hdhomerun://<device id>`. It never changes, so neither does the source's identity or its catalog's fingerprint.
- A new saved field, `device_address`, has the address last seen. It is in neither the identity nor the fingerprint.
- The catalog stores `hdhomerun:v<number>` for a channel, as portals store `PORTAL_LINK`. `DirectPlaylist.stream` makes the address when it plays.
- If the device does not answer at `device_address`, look for its ID once, save the new address and try again. A different device at the old address is not accepted.
- An earlier version of the app reads an unknown type as `m3u` and would save it so. The `hdhomerun://` prefix therefore decides the type when settings are read.

### Tuners

- `TunerCount` goes in `details['connections']`, which already becomes `max_streams`. Panes and recordings then share the limit with no new code.
- Another device or a Tvheadend server can use the tuners too. The app cannot know beforehand, so a failure to play is explained afterwards: a worker reads `status.json`, and if every tuner is busy the message says so. Without `status.json` the usual message is shown.
- This check runs once for each failure, not on a timer, and its answer is dropped if the user has moved on.

### Network

- All requests have connect and read timeouts, a size limit, and run on workers.
- The device is reached directly, never through the HTTP proxy. `configure_session` and `stream_proxy` skip a proxy only for this computer or `no_proxy` today.
- Stream addresses are made from the address that answered, not from the `URL` in the reply.
- `DeviceAuth` is a credential. It is never saved or logged.

## Steps

Each step is one or more commits on `main`, with tests, and leaves the app usable. The type is not offered in Add TV Source until step 3.

### 0. Settle the open questions on a device

1. With every tuner in use, change the channel in one pane. Is the old tuner free before the new stream asks for one? If not, playing needs a short retry on 805.
2. Stop a recording and start another at once: the same question for FFmpeg.
3. Does the device answer on macOS and Windows with the default firewall? macOS asks for permission to use the local network. Check whether the app's `Info.plist` needs a text for it.

**Done when** each has an answer in this file.

### 1. Find and read a device

- Move discovery out of `core/hdhomerun.py` into a new `core/hdhomerun_discovery.py`. The old module imports `tuners` and is left out of the build without Tvheadend. It keeps importing the moved names, so the Windows server code does not change.
- New `core/hdhomerun_http.py`: `discover.json`, `lineup.json`, `status.json`, and the meaning of the error numbers.

**Done when** a fake device in the tests is found and read, also when it is slow, sends broken or huge replies, or goes away.

### 2. Channels and playback

- `fetch_source` and `read_source` get a branch for the type.
- Channels are keyed by their number in the lineup. Groups are TV, Radio and Favorites.
- Copy-protected channels and those with `Subscribed: 0` are left out, and the source's page says how many.
- `DirectPlaylist.stream` makes the address and finds a device that moved.

**Done when** a source written in the settings loads, plays, survives a new address and opens its saved list offline.

### 3. Add TV Source

- An **HDHomeRun** card: "Watch a TV tuner on your network."
- It lists the devices found, with a field for the address when none is. Looking for them can be cancelled and repeated.
- A device already added is shown as added. An empty lineup says to scan on the device's page and opens it.
- The source's page shows the number of tuners, and has no fields for a login or headers.

**Done when** the whole path works by keyboard, and the wording follows the rules for text users see.

**This is the first version worth releasing**, with recording from step 4 if it is ready.

### 4. Tuner limits, recording and Chromecast

- The busy message, in panes, recordings and on a television.
- A planned recording takes a tuner before what is being watched, as for other sources.
- Check that FFmpeg records MPEG-2 and H.264 video with AC-3, AAC and MP2 sound, and that channels a Chromecast cannot play are converted as they are now.
- Signal strength and quality in the playback information, where `status.json` has them.

**Done when** two streams and a planned third behave as described on a 2-tuner device.

### 5. Guide

- An XMLTV address chosen by the user, and the search for free guides, already work for this kind of source. Check them with real channel names.
- SiliconDust's guide is offered, off by default: "Get the guide from HDHomeRun". Turning it on sends the device's access code to SiliconDust, and the dialog says so.
- `DeviceAuth` is read from the device before each download. The next one is 20 to 28 hours later at random, as SiliconDust asks. The guide has 2 days without their subscription and 14 with it.
- An empty guide says there is none for this area. It does not replace one that has programs.

**Needs a tester** where the guide has data. How its channels match the lineup is not known, since the reply here was empty. Without a tester, leave SiliconDust's guide out.

## Tests

A local fake device serves the three JSON files and streams, and can be slow, busy, moved or gone. Nothing in the tests uses a real one.

| Area | Cases |
|---|---|
| Discovery | None, one, several, two networks, cancelled, closed while looking |
| Lineup | Empty, broken, too large, radio, protected, not subscribed, channel removed while it plays |
| Address | Moved, another device at the old address, gone, answer after the source was changed or removed |
| Tuners | Busy at the start, busy with other devices, `status.json` missing, repeated channel changes |
| Settings | Kept after a restart, opened by an earlier version and back |
| Builds | Full suite, and both reduced builds with `packaging/test_smaller_build.py` |
| Platforms | Linux and Windows in CI, the macOS run by hand for discovery |

## Risks

| Risk | Answer |
|---|---|
| Users expect a guide and see none | Say so when the source is added, and offer the XMLTV address there |
| A built-in Tvheadend uses the same tuners | The busy message. The app does not take tuners from the server. |
| Discovery is blocked by a firewall | The search that asks each address, then the address field |
| Models differ: ATSC 3.0 and CableCARD were not tested | Ask for testers before calling them supported |

## Decisions needed

1. **Radio channels:** shown in their own group (proposed), or left out?
2. **First release:** steps 1 to 4 together (proposed), or without recording?
3. **SiliconDust's guide:** wait for a tester in a covered area (proposed), or leave it out for good?
