"""HLS quality choices from mpv's stream metadata. No playlist fetches."""

import re
from collections import Counter


def _number(value):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return -1


def _label(height, rate):
    speed = f'{rate / 1_000_000:.3g} Mb/s' if rate >= 1_000_000 else f'{rate / 1000:g} kb/s'
    return f'{height}p · {speed}' if height > 0 else speed


def _editions(properties):
    """``(rate, id, height)`` of each quality that has a picture, where mpv groups them into editions."""
    rows = []
    for edition in properties.get('edition-list') or ():
        rate = _number((edition.get('metadata') or {}).get('variant_bitrate'))
        size = re.search(r'\b\d+x(\d+)\b', str(edition.get('title', '')))
        if rate > 0 and size and _number(edition.get('id')) >= 0:
            rows.append((rate, edition['id'], _number(size[1])))
    return rows


def edition_with_picture(properties, bitrate):
    """The edition to change to when mpv chose one with sound alone, or None.

    mpv 0.42 takes the lowest quality, or the best within a limit, whether or
    not it has a picture. ``bitrate`` is that choice: 'max', 'min' or a limit.
    """
    rows = _editions(properties)
    current = properties.get('current-edition')
    known = {edition.get('id') for edition in properties.get('edition-list') or ()}
    if not rows or current not in known or any(key == current for _, key, _ in rows):
        return None
    if bitrate == 'max':
        return max(rows)[1]
    fits = [] if bitrate == 'min' else [row for row in rows if row[0] <= bitrate]
    return (max(fits) if fits else min(rows))[1]


def variants(properties):
    """Return the menu choices, current id and mpv option for this stream.

    An ordinary file can have several camera angles, and a transport stream
    can carry unrelated channels. Only offer variants with HLS bitrates.
    """
    videos = [t for t in properties.get('track-list') or ()
              if t.get('type') == 'video' and not t.get('albumart') and not t.get('image') and not t.get('external')]
    current = next((t.get('id') for t in videos if t.get('selected')), None)
    rows = []
    # mpv 0.42 groups HLS programs into editions. Only the current edition's
    # tracks are visible. Require dimensions in mpv's title to avoid offering
    # an audio-only rendition that would leave the user without a picture.
    if properties.get('edition-list'):
        option = 'edition'
        rows = _editions(properties)
        current = properties.get('current-edition')
        if not any(key == current for _, key, _ in rows):
            # Sound alone plays. The way back to a picture must stay.
            current = None
    else:
        option = 'vid'
        for track in videos:
            rate = _number(track.get('hls-bitrate'))
            if rate > 0 and _number(track.get('id')) > 0:
                rows.append((rate, track['id'], _number(track.get('demux-h'))))

    if len(rows) < 2 or (option == 'vid' and not any(key == current for _, key, _ in rows)):
        return [], None, None
    labels = [(key, _label(height, rate)) for rate, key, height in sorted(rows, reverse=True)]
    counts = Counter(label for _, label in labels)
    return [(key, label if counts[label] == 1 else f'{label} ({key})') for key, label in labels], current, option


def _programs(track):
    ids = track.get('program-ids') or [track.get('program-id')]
    return {i for i in ids if isinstance(i, int) and i >= 0}


def _comes_with(audio, video):
    """Whether a sound track is read along with a picture. True as well where that is not known."""
    programs = _programs(video)
    if programs and _programs(audio):
        return bool(programs & _programs(audio))
    # Some streams have no program id. Leave independent sound alone.
    return _number(audio.get('hls-bitrate')) <= 0 or audio.get('hls-bitrate') == video.get('hls-bitrate')


def foreign_audio(tracks):
    """Ids of the sound tracks of qualities other than the one that plays: with one of them, both would be downloaded."""
    videos = [t for t in tracks if t.get('type') == 'video' and not t.get('external') and _number(t.get('hls-bitrate')) > 0]
    playing = next((t for t in videos if t.get('selected')), None)
    if playing is None or len(videos) < 2:
        return set()
    return {t.get('id') for t in tracks if t.get('type') == 'audio' and not t.get('external') and not _comes_with(t, playing)}


def matching_audio(tracks, video_id, always=False):
    """Move muxed audio with the picture so FFmpeg can stop reading the old variant.

    None when what plays comes with it already, or its id with ``always``.
    """
    video = next(t for t in tracks if t.get('type') == 'video' and t.get('id') == video_id)
    audio = [t for t in tracks if t.get('type') == 'audio' and not t.get('external') and t.get('id')]
    playing = next((t for t in audio if t.get('selected')), None)
    if not playing or len(audio) < 2:
        return None
    if _comes_with(playing, video):
        return playing['id'] if always else None
    matches = [t for t in audio if _comes_with(t, video)]
    if not matches:
        return None
    # Keep the chosen language and audio description when both programs have them.
    return max(matches, key=lambda t: (t.get('lang') == playing.get('lang'),
                                       t.get('visual-impaired') == playing.get('visual-impaired'),
                                       bool(t.get('default'))))['id']
