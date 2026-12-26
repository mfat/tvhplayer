# TV sources: kinds, sessions, builds and settings

How the app treats a source of channels, whatever it is. Tvheadend is one kind and can be left out of a build ([#113](https://github.com/mfat/tvhplayer/issues/113)).

## Add a kind of source

Subclass `SourceProvider` (`core/sources.py`) and register it with the window's `sources`, after the two in `source_providers.py`. The window needs no change.

| Member | Purpose |
|---|---|
| `id` | Names the kind. It never changes. |
| `entries()` | What is saved and can be used now, in order. Nothing is opened. |
| `info(entry)` | A `SourceInfo`: a key that survives edits, moves and renames, the name, and the `Capability` set. What is not declared is off in menus, buttons and the actions behind them. Never put an address or login in the key. |
| `open(entry, refresh, last_key)` | A new `SourceSession`, whose `load` returns a `ServerSnapshot` (whole list) or a `CatalogSnapshot` (pages) and whose `resolve` returns a `Stream`. |
| `label(entry)`, `ready(entry)` | Its icon and type in lists, and why it cannot be opened now. |
| `add_name`, `add_words`, `add(parent)` | Its card in Add TV Source, and what follows when it is chosen. |
| `edit(entry, parent)`, `remove(entry)` | Used by its page in TV Sources. With `plain_page = False` it has none. |

A provider saves its own entries; the settings keep keys they do not know. `tests/test_source_window.py` has a complete example, `SavedAerial`.

## Who owns a session

- A load (`ChannelFetch`) opens one and owns it until its list is shown. Superseded, failed or cancelled, it closes it.
- `OpenSource` (`core/open_source.py`) then owns the session of the source shown, a server's connection inside it, and closes the one before. Nobody else closes it.
- Another pane, a reconnect, a recording and a television use `sources.find(key).open()` and close what they opened. `apart()` keeps the source as it was while the user edits it.
- Results are matched by source key, list revision and play generation. `close` is final, and work that ends later raises `SourceClosed`.

## Builds

There is one build for each system, and all of them support Tvheadend servers. The Linux packages come with the built-in server. The Windows app offers it as a download that runs in WSL, and people who have it keep it. The macOS app has none.

`packaging/leave_out.py` deletes a part from a copy of the code. It is for tests, which show that the parts stay apart. No released package is made that way. For trying it, `LEAVE_OUT=server packaging/appimage/build-appimage.sh VERSION OUTDIR` makes an AppImage without the built-in server, as does the Linux packages workflow, which keeps it among its artifacts.

| Left out | What must still work |
|---|---|
| `server` | Everything but the built-in server, its download and WSL |
| `tvheadend` | Playlists and accounts, without any code for a server |

The window imports what only a server needs from `core/tvheadend.py`, and what only the built-in one needs from `local_server.py`. Each has `PRESENT`. Without the files a name from there is a stand-in that raises `Missing` when used. The windows, pages and jobs that only a server has are in `server_*.py`, and shared files take them from `server_ui.py`, which loads each file when it is first used. A widget both kinds of source use belongs in `source_widgets.py`. Add a new Tvheadend module to `leave_out.py` and to one of these three doors, never to a shared module.

`tests/test_import_boundary.py` and `tests/test_smaller_builds.py` show within the standard suite that the parts stay apart: the second starts the app on a copy without those files. The whole suite is no longer run on such a copy, since no released build is made that way. A test that needs a server has the marker `servers`, one that needs the built-in server `builtin`, and a whole file calls `needs_servers()` or `needs_builtin()` from `tests/builds.py` before its imports.

## Settings

Version 2 (`settings_version`) saves the source shown as `selected_source`, its key. `last_server` and `last_direct` are still written for earlier versions of the app. Where they disagree, an earlier version saved last and they are believed.

The settings of version 1 are kept beside the new ones as `tvhplayer.conf.v1` before the first save, once. If that copy cannot be written, nothing is saved and it is tried again. To go back, quit the app and rename the copy to `tvhplayer.conf`; what was changed since is lost. An earlier version of the app also reads the new file.

A saved server this build or computer cannot use stays in the settings in its place, with everything that belongs to it, and comes back with the part that uses it.
