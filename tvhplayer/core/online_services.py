"""The services on the internet that recommendations may ask, and how they are asked. No Qt imports.

Nothing is asked until the user turns on online recommendations. Each service
can be turned off by itself.
"""

import time

TVMAZE, SPORTSCORE = 'tvmaze', 'sportscore'
SERVICES = (TVMAZE, SPORTSCORE)
# Far below what each of them allows, and longer when one asks for it.
BETWEEN_SECONDS = 1.0
PAUSE_SECONDS = 60


class Busy(Exception):
    """The service asked to wait, or is not to be asked any more."""


def clean_services(raw):
    """As saved in the config. One that is unknown to an earlier choice stays off."""
    return [key for key in SERVICES if key in raw] if isinstance(raw, list) else list(SERVICES)


class PoliteService:
    """Asks one service, a request at a time. For a worker: ``get`` blocks.

    ``stopped`` is asked before each request, so that one turned off is left alone at once.
    """

    def __init__(self, name, most_bytes, clock=time.time, wait=time.sleep, stopped=lambda: False):
        self._name, self._most, self._clock, self._wait, self._stopped = name, most_bytes, clock, wait, stopped
        self._next, self._paused = 0.0, 0.0

    def get(self, session, address, params=None):
        """The bytes of the answer."""
        now = self._clock()
        if now < self._paused:
            raise Busy(f'{self._name} asked to wait')
        if now < self._next:
            self._wait(min(BETWEEN_SECONDS, self._next - now))
        if self._stopped():
            raise Busy(f'{self._name} is not to be asked')
        self._next = self._clock() + BETWEEN_SECONDS
        # No name of the app's user, only of the app.
        answer = session.get(address, params=params, timeout=(5, 10), headers={'User-Agent': 'TVHplayer'}, stream=True)
        try:
            if answer.status_code == 429:
                try:
                    pause = min(3600, max(PAUSE_SECONDS, int(answer.headers.get('Retry-After', 0))))
                except ValueError:
                    pause = PAUSE_SECONDS
                self._paused = self._clock() + pause
                raise Busy(f'{self._name} asked to wait')
            answer.raise_for_status()
            data = answer.raw.read(self._most + 1, decode_content=True)
        finally:
            answer.close()
        if len(data) > self._most:
            raise ValueError('Too large an answer')
        return data
