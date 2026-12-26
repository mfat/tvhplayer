# Movies and series of an Xtream Codes account

What an Xtream Codes server says about its movies and series, as recorded from one real account on 26 December 2026. There is no official specification. Everything under **Recorded** was seen in that account's replies. Everything under **Not seen** is still an assumption, and code must not depend on it without a new recording.

No title, address or login from the account is kept here or in the repository. [The stand-in server](../tests/fake_xtream.py) answers in the same shapes with made-up titles, and [its tests](../tests/test_fake_xtream.py) keep it in step with the app's reader.

## Recorded

Every request is `GET <server>/player_api.php?username=…&password=…`, with `action` and one more parameter where listed. Every reply was HTTP 200 with JSON, also for things that do not exist.

| Request | Reply |
| --- | --- |
| no `action` | `{"user_info": {…}, "server_info": {…}}`. `auth` is the number 1. `max_connections`, `active_cons`, `exp_date` and `is_trial` are text. `allowed_output_formats` is a list. |
| `get_vod_categories`, `get_series_categories` | A list of `{"category_id": text, "category_name": text, "parent_id": number}`. |
| `get_vod_streams` | A list of movies. 5,923 movies were 1.9 MB and took 11 s. |
| `get_vod_streams&category_id=<unknown>` | `[]` |
| `get_vod_info&vod_id=<stream_id>` | `{"info": {…}, "movie_data": {…}}`, about 3.5 KB, 3 s. |
| `get_vod_info&vod_id=<unknown>` | `{"info": []}` |
| `get_series` | A list of shows, without their episodes. 683 shows were 0.5 MB and took 4 s. |
| `get_series_info&series_id=<series_id>` | `{"seasons": […], "info": {…}, "episodes": {…}}`, 14 to 58 KB, under 1 s. |
| `get_series_info&series_id=<unknown>` | `[]` |

### A movie in `get_vod_streams`

| Key | Seen |
| --- | --- |
| `stream_id` | A number, different for every movie. |
| `name` | Text. The year is often at its end in brackets. |
| `stream_type` | Always `movie`. |
| `container_extension` | `mkv`, `mp4` or `avi`. Never empty. |
| `category_id` | Text. One category for each movie. |
| `stream_icon` | An `https` picture address on another host, or empty (6%). |
| `rating` | A number, text or empty. `rating_5based` is always a number. |
| `added` | Seconds since 1970, as text. |
| `num`, `custom_sid`, `direct_source` | A number, and two that were always empty. |

`get_vod_info` adds, under `info`: `name`, `o_name`, `plot` and `description`, `genre`, `cast`, `director`, `releasedate`, `duration_secs` (a number), `duration` (`hh:mm:ss`), `cover_big`, `movie_image`, `backdrop_path` (a list), `youtube_trailer` (text or null), `tmdb_id`, and `video` and `audio` as FFprobe wrote them. `movie_data` repeats `stream_id`, `name`, `added`, `category_id` and `container_extension`.

### A show in `get_series`

`series_id` (a number, different for every show), `name`, `cover`, `plot`, `cast`, `director`, `genre`, `releaseDate`, `last_modified` (seconds as text), `rating` (text), `rating_5based`, `backdrop_path` (a list or empty), `youtube_trailer`, `episode_run_time` (minutes as text) and `category_id`. Any of the descriptive ones can be empty.

### A show in `get_series_info`

- `info` has the keys of the show in the list, without `series_id` and `num`.
- `seasons` is a list of `{"season_number": number, "name", "episode_count": number, "air_date", "cover", "cover_big", "overview", "id"}`.
- `episodes` is an object. Its keys are season numbers as text (`"1"`, `"2"`). Each value is a list of episodes.
- An episode has `id` (text, the number in its address), `episode_num` (a number), `season` (a number), `title` (`<show> - S01E02 - <episode title>`), `container_extension`, `added`, and `info` with `duration_secs`, `duration`, `movie_image`, `plot`, `releasedate` and FFprobe's `video` and `audio`.

### Addresses

The account's own playlist (`get.php?type=m3u_plus&output=ts`) was compared with the lists. No stream was opened.

| What | Address | Check |
| --- | --- | --- |
| Movie | `<server>/movie/<user>/<password>/<stream_id>.<container_extension>` | All 5,923 movies of the list were in the playlist with the same number and extension. |
| Episode | `<server>/series/<user>/<password>/<episode id>.<container_extension>` | All 29 episodes of the two shows asked for were in the playlist with the same number and extension. |
| Channel | `<server>/<user>/<password>/<stream_id>`, with no kind and no extension | The playlist lists channels this way. The app builds `<server>/live/<user>/<password>/<stream_id>.ts` itself. |

A movie's address was asked for two small pieces, at its start and 50 MB in. Both came back as HTTP 206 with the whole length, after one redirect to another host: a place in a movie can be gone to.

In the playlist every entry has the duration `-1`. A movie has its category in `group-title`. An episode is named `<show> S01 E02`, with a space, and has the show's category in `group-title` and nothing that names the show's `series_id`. All 9,574 episode names had that form.

## Not seen

- A server under a path (`https://host/panel/player_api.php`). The app's reader allows for it.
- A reply other than HTTP 200, a login that is refused, an ended or blocked account. The app's present login check covers those and has tests.
- `episodes` as a list, a show without `seasons`, or seasons that `seasons` does not list. Read `episodes` and treat `seasons` as names only.
- `direct_source` with an address in it, an empty `container_extension`, or two movies with one `stream_id`.
- Whether asking for a list or for details counts as one of the account's streams. The account reported 3 active streams with a limit of 1 while the lists were read, and nothing was refused.
- Other server programs that speak this protocol.
