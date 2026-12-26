"""Stand-ins for parts of the app that this build was made without. No Qt imports."""

from .errors import TvhError


class Missing(TvhError):
    """A part of the app that is not in this build was used."""


# The names that were used all the same. Tests look at it: nothing should be.
used = []


class _Absent(type):
    """A class nothing is an instance of, and that cannot be made or called."""

    def __call__(cls, *_args, **_kwargs):
        used.append(cls.__name__)
        raise Missing(f'{cls.__name__} is not in this build')


def absent(name, present):
    """For a module's ``__getattr__``: a stand-in for ``name`` where the part is not ``present``."""
    if present or name.startswith('_'):
        raise AttributeError(name)
    return _Absent(name, (), {})
