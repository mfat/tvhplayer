# Movies and series

How TVHplayer reads, saves, shows and plays the movies and series of a source it plays by itself: a playlist or an Xtream Codes account. A Tvheadend server imports live channels only, and a Stalker portal has channels only.

One switch, `MOVIES_AND_SERIES` in `core/features.py`, turns all of it off: then nothing is read, saved or shown, and the app is as it was before.

See also [what an Xtream Codes account says](xtream-movies-and-series.md) and [sources](sources.md).

## What is a movie or an episode

Only the address decides. An entry of a playlist is a movie when its address is `/movie/<user>/<password>/<name>` at the root of a server, and an episode when it is `/series/…`: the form Xtream Codes servers use. A group called Movies, a length, an `.mp4` ending or `S01E02` in a name are also had by channels, so none of them makes an entry a movie.

The user can correct this for one entry or for a whole group (`core/media_state.py`, `Rules`). A correction of the entry wins over one of its group. An entry in two groups that were corrected differently stays what its address says, and is counted (`undecided`).

A TVHeadend import still leaves movies and episodes out, as before: `parse_playlist` and `read_source` read them only when asked (`media=True`).

## Shows

A playlist names an episode in one line and says nothing else of its show. `core/series.py` reads two forms, `North Bay S02 E03` and `North Bay 2x03`, with what follows as the episode's own title. Shows are told apart by name, ignoring case and spacing; a year, language or edition in the name keeps them apart.

- Seasons are listed in order of number, then season 0 as specials, then episodes without a number.
- Two entries with one season and episode number are both listed.
- An episode whose name has neither form belongs to no show. Such episodes are listed together and are not counted as a show.
- The next episode is named only when it is certain: this episode and the next number are each listed once.

## Where it is saved

| File | What |
| --- | --- |
| `iptv/<source>.sqlite3` | The channel list, and in tables of their own (`media_…`) the movies, shows, episodes, their groups and a search index. The channel tables are unchanged, so an older TVHplayer reads the file as it always did. |
| `iptv-media-state.sqlite3` | How far each title was watched, and the corrections. Keys and titles only: no address or header. |

A playlist's movies and series belong to the channel list they were read with. When any other list is saved, by this program or an older one, they are no longer shown and the source says they must be read again. An account's sections will be fetched apart and have revisions of their own.

### Keys

What was watched is kept under a key that outlasts a refresh:

- For an account's address: the server, the user and the account's number of the title. Not the password and not the file ending, so both may change.
- For any other address: the whole address. A link that is signed anew each time is a new title, and the user can say which one it was (`MediaState.relink`).
- Never a title, a guide id or a position in the list. The same number as a channel, a movie and an episode is three keys.
- Two entries with one address get a key each, by their order.

Before a saved position is used, the title under its key is compared with what was watched (`same_title`): another account, other episode numbers, another year or a title that shares no word with the old one means the number went to something else.

## An Xtream Codes account

An account lists its movies and series when asked, apart from its channels (`core/xtream_media.py`). Opening an account asks for its channels only.

- Each section is fetched to a file and saved as a whole, with a revision of its own. Reading the channels again leaves both sections as they are, and a section that fails leaves the other and the channels.
- The list of series has no episodes. A show's episodes are asked for the first time it is opened, once however many ask at the same moment, and kept until the section is read again. An answer that arrives after that is dropped.
- A title is saved by the account's number and file ending, without the login. Its address is made when it is played, with the login of now, so a changed password keeps everything. Another user of the same server sees nothing of the first.
- An entry without a number or a file ending is left out. Neither is guessed.
- An account with movies and series but no channels is a source.

## Refreshing

- Movies and episodes are staged in the same transaction as the channels and published together. Stopping, a failure, a full disk or a killed process leaves the list saved before.
- A playlist with only movies and episodes is a source.
- A refresh that would empty a part that had something (channels, movies or episodes) is refused with `SectionLost`, which carries the numbers before and after. The list saved before stays. The user can accept the loss; that is valid only for the revision they were shown.
- With both parts turned off for a source, the playlist is read as for channels only, which passes over the rest at once and counts it.
- Removing a source removes its saved titles, what was watched and its corrections. A position that arrives in the ten minutes after is refused.

## In the window

- **Movies** and **Series** are in the rail for a source that has them, between Channels and Program Guide (`media_view.py`, `media_window.py`). Looking at a list starts and stops nothing. The view looked at last is remembered for each source; a source without channels opens on its movies.
- A list is read a page of 100 at a time, with 12 pages kept. Every question goes to a session on a worker, and an answer for a list, a search or a source that was left meanwhile is dropped.
- A movie or an episode plays in a pane as what it is, not as a channel or a recording (`media_playing.py`), with the controls a recording has. Its place is written at the start, every 15 seconds, at a pause and a jump, and however it ends. It counts among the streams of its provider. Next and previous channel and Record are not for a movie.
- A title is finished when it ran to its end or was left in its last twentieth, never less than a minute. A stream that broke keeps its place, and so does a title whose length is not known. An episode that ran to its end offers the next one, which is never started by itself.
- A title whose length the player does not know plays and keeps its place, but shows no timeline.
- **Open in Another Player** gives the address to VLC, mpv or another program (`core/external_player.py`): the one found first, or the one chosen when none was found, which is kept as `external_player` in the settings. It is refused while the provider has no stream left.
- Posters are fetched four at a time without anything of the source, decoded to at most 512 pixels, and kept on disk within 200 MB for all sources together (`core/artwork.py`).
- One entry of a playlist can be moved between its parts from its right-click menu (**Treat as**), after a question. A whole group is corrected on the source's page.
- **Live channels only**, among **More Options** when a source is added, passes over its movies and series.
- Favorites are for channels. A movie or a series is not a favorite; Continue watching and the watched mark are what is kept of them.

## Measured

Linux, Python 3.14, SQLite with the trigram index, processor time of one import in one process. The large list is the 200,000-entry list of the plan: 60,000 channels, 40,000 movies and 100,000 episodes of 1,000 shows, 29 MB.

| | Large list | A real account's list (25,303 entries) |
| --- | --- | --- |
| Channels only, before this work | 5.3 s | |
| Channels only, now | 4.1 s | 0.9 s |
| With movies and series | 13.5 s | 2.4 s |
| Saved size | 62 MB (15 MB of it channels) | |

The plan set a first budget of twice the time of channels only. That is missed, at 2.5 times, and the budget was wrong: 70% of the list is movies and episodes, which used to be passed over before their line was read. Each now costs about 67 µs to read, tell apart and save, slightly less than a channel. The budget that holds is that **a movie or an episode costs no more to import than a channel**, and that a source with both parts turned off imports as fast as before.

Reading, on the same large list, with the plan's targets of 10 ms for a page and 50 ms for the first matches:

| | 95th percentile |
| --- | --- |
| Any page of 100 movies | 0.8 ms |
| Any page of 100 shows | 1.7 ms |
| The seasons and one season of a show | 0.8 ms |
| First 100 movies of a search | 1 to 3 ms |
| First 100 shows of a search | 0.3 to 6 ms |
| First 100 shows of a search of two letters, which reads line by line | 37 to 60 ms |
| Opening the saved list | 2 to 4 ms |

A real account, read with this code over the internet: 9,806 channels in 7 s, then 5,923 movies in 4 s and 683 series in 3 s, each by itself. A show's episodes took 0.8 s the first time it was opened and 3 ms after. Everything saved was 6 MB.

The two-letter search is over its target on a busy computer.

The window, with 40,000 movies and 20,000 episodes of 500 shows in one playlist (`tests/test_responsiveness.py`), longest time it did not answer:

| | Longest pause |
| --- | --- |
| Opening the source | 31 to 77 ms |
| Showing the movies and jumping to the last | 23 to 30 ms |
| Typing a search, a key every 120 ms | 17 to 25 ms |
| Showing the shows and opening one | 31 to 39 ms |

Before the list was told that its rows are equally tall and was laid out a part at a time, showing the movies kept the window waiting 5.4 s: every row was measured, and measuring a row read its page.

Not measured or tried: Windows and macOS, a real movie in the real window, and posters from a real provider.
