"""The Windows built-in server's image, downloaded only when the user asks for it. No Qt imports.

The packages have the image's identity (manifest.json) and where to get it
(download.json), not the image. A download goes to a folder of its own beside
the cache, is resumed after an interruption, and takes its place only once its
content has the checksum in the package's manifest.
"""

from __future__ import annotations

import hashlib
import json
import lzma
import os
import re
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path

import requests

from .backend_bundle import read_manifest
from .dns_errors import dns_problem
from .proxy import configure_session

ARCHIVE, COMPRESSED, OFFER = 'tvheadend.tar', 'tvheadend.tar.xz', 'download.json'
CHUNK = 1024 * 1024
TIMEOUT = (10, 30)
# Kept free beside what the download itself needs.
SPARE_BYTES = 200 * 1024 * 1024
# An attempt that was cancelled may still wait for the network while the next one begins.
_turn = threading.Lock()
_DIGEST = re.compile(r'[0-9a-f]{64}')


class DownloadError(Exception):
    """Why there is no image, in words for the user."""


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Offer:
    url: str
    # Of the compressed file, and of the image unpacked.
    size: int
    sha256: str
    unpacked: int


def read_offer(directory):
    """Where the image of the package in ``directory`` can be had, or None."""
    try:
        data = json.loads((Path(directory) / OFFER).read_text(encoding='utf-8'))
        offer = Offer(data['url'], data['size'], data['sha256'], data['unpacked'])
        usable = (data['schema'] == 1 and offer.url.startswith('https://') and _DIGEST.fullmatch(offer.sha256)
                  and type(offer.size) is int and type(offer.unpacked) is int and min(offer.size, offer.unpacked) > 0)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return offer if usable else None


def image_folder(root, packaged):
    """The folder under ``root`` for the image that the package needs."""
    return Path(root) / read_manifest(packaged)['sha256'][:16]


def downloaded_image(root, packaged):
    """That folder once the image is there, else None. Its content was checked when it was downloaded."""
    try:
        folder, wanted = image_folder(root, packaged), read_manifest(packaged)['sha256']
        if (folder / ARCHIVE).is_file() and read_manifest(folder)['sha256'] == wanted:
            return folder
    except (OSError, ValueError, TypeError):
        pass
    return None


def _check_room(folder, offer, have):
    need = offer.size - have + offer.unpacked + SPARE_BYTES
    if shutil.disk_usage(folder).free < need:
        raise DownloadError(f'There is not enough free space. It needs {max(1, round(need / 1e9, 1)):g} GB.')


def _digest_of(path, cancelled):
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        while data := handle.read(CHUNK):
            if cancelled():
                raise Cancelled
            digest.update(data)
    return digest


def _get(offer, part, progress, cancelled, session):
    """Fill ``part`` up to the offered size, going on after what is there."""
    have = part.stat().st_size if part.exists() else 0
    if have > offer.size:
        part.unlink()
        have = 0
    _check_room(part.parent, offer, have)
    digest = _digest_of(part, cancelled) if have else hashlib.sha256()
    if have < offer.size:
        headers = {'User-Agent': 'TVHplayer', 'Accept-Encoding': 'identity'}
        if have:
            headers['Range'] = f'bytes={have}-'
        with session.get(offer.url, headers=headers, timeout=TIMEOUT, stream=True) as answer:
            answer.raise_for_status()
            if have and answer.status_code != 206:
                have, digest = 0, hashlib.sha256()
            with part.open('ab' if have else 'wb') as handle:
                for data in answer.iter_content(CHUNK):
                    if cancelled():
                        raise Cancelled
                    have += len(data)
                    if have > offer.size:
                        break
                    handle.write(data)
                    digest.update(data)
                    progress('download', have, offer.size)
    if have < offer.size:
        raise DownloadError('The download was interrupted. Try again to go on from there.')
    if have > offer.size or digest.hexdigest() != offer.sha256:
        part.unlink(missing_ok=True)
        raise DownloadError('The download was damaged. Try again.')


def _unpack(part, target, wanted, size, progress, cancelled):
    digest, written = hashlib.sha256(), 0
    with lzma.open(part) as packed, target.open('wb') as handle:
        while data := packed.read(CHUNK):
            if cancelled():
                raise Cancelled
            written += len(data)
            if written > size:
                break
            handle.write(data)
            digest.update(data)
            progress('unpack', written, size)
    if digest.hexdigest() != wanted:
        raise DownloadError('The download was damaged. Try again.')


def fetch_image(root, packaged, progress=lambda stage, done, total: None, cancelled=lambda: False, session=None):
    """Download the image the package needs and return its folder. Blocks.

    Raises DownloadError, or Cancelled once ``cancelled()`` says so. What was
    downloaded until then stays, for the next attempt.
    """
    offer = read_offer(packaged)
    if offer is None:
        raise DownloadError('The built-in server cannot be downloaded for this version.')
    while not _turn.acquire(timeout=0.2):
        if cancelled():
            raise Cancelled
    own = session is None
    session = session or requests.Session()
    try:
        if own:
            configure_session(session, offer.url)
        wanted, folder = read_manifest(packaged)['sha256'], image_folder(root, packaged)
        folder.mkdir(parents=True, exist_ok=True)
        part, fresh = folder / (COMPRESSED + '.part'), folder / (ARCHIVE + '.new')
        try:
            _get(offer, part, progress, cancelled, session)
            try:
                _unpack(part, fresh, wanted, offer.unpacked, progress, cancelled)
            except (lzma.LZMAError, EOFError, DownloadError) as error:
                part.unlink(missing_ok=True)
                raise DownloadError('The download was damaged. Try again.') from error
            # The archive last: it is what says that the image is here.
            for name in ('manifest.json', OFFER):
                shutil.copyfile(Path(packaged) / name, folder / name)
            os.replace(fresh, folder / ARCHIVE)
            part.unlink(missing_ok=True)
        finally:
            fresh.unlink(missing_ok=True)
        _remove_others(root, folder)
        return folder
    except requests.RequestException as error:
        raise DownloadError(dns_problem(error) or 'The download stopped. Check the internet connection and try again.') from error
    except (OSError, ValueError) as error:
        raise DownloadError(f'The server could not be saved: {error}') from error
    finally:
        if own:
            session.close()
        _turn.release()


def _remove_others(root, kept):
    """Images of earlier versions: only folders that are named as ours are."""
    for folder in Path(root).iterdir():
        if folder != kept and re.fullmatch(r'[0-9a-f]{16}', folder.name) and folder.is_dir() and not folder.is_symlink():
            shutil.rmtree(folder, ignore_errors=True)
