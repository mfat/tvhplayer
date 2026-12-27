"""The backgrounds of the start screen, by name. No Qt imports."""

import random

RANDOM, BLACK = 'random', 'black'
# The words and buttons over a background: as on black, on a dark picture, on a strong color, or dark on a light one.
ON_BLACK, ON_DARK, ON_COLOR, ON_LIGHT = 'black', 'dark', 'vivid', 'light'
# In the order of Settings: its name as saved, its title, and what stands over it.
BACKDROPS = (
    (BLACK, 'Black', ON_BLACK),
    ('flow', 'Flow', ON_DARK),
    ('picture', 'From the picture', ON_DARK),
    ('rings', 'Still rings', ON_DARK),
    ('drift', 'Drift', ON_DARK),
    ('vivid_flow', 'Vivid flow', ON_COLOR),
    ('sunset', 'Sunset hills', ON_COLOR),
    ('aurora', 'Aurora', ON_COLOR),
    ('prism', 'Prism beams', ON_COLOR),
    ('signal', 'Signal rings', ON_COLOR),
    ('daylight', 'Daylight', ON_LIGHT),
    ('meadow', 'Meadow', ON_LIGHT),
    ('blossom', 'Blossom', ON_LIGHT),
)
KEYS = tuple(key for key, _title, _look in BACKDROPS)
TITLES = {key: title for key, title, _look in BACKDROPS}
LOOKS = {key: look for key, _title, look in BACKDROPS}
# Those in which nothing moves, so that no clock is kept for them.
STILL = frozenset((BLACK, 'rings'))


def clean_backdrop(raw):
    """As saved. One that this version does not know is a random one."""
    return raw if raw == RANDOM or raw in KEYS else RANDOM


def pick(choice, chooser=random):
    """The background for this run of the app. Black is only shown when it is chosen."""
    if choice == RANDOM:
        return chooser.choice([key for key in KEYS if key != BLACK])
    return choice if choice in KEYS else BLACK
