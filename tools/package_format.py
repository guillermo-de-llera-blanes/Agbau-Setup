"""Shared by the offline signer and the fixed, manually installed verifier."""
import hashlib
import json
from pathlib import Path
import re
import stat
import struct
import subprocess
import tempfile
import zipfile

MODELS = ('agbau-1', 'agbau-2', 'baby')
FILES = ('index.html', 'app.js', 'app.css', 'agbau-1-2-mappings-colour.png',
         'agbau-mappings-colour.png', 'agbau-mint-logo.png', 'favicon.svg')
META = ('manifest.json', 'manifest.sig')
MAX_BYTES = 12 * 1024 * 1024
LIMITS = {'manifest.json': 16384, 'manifest.sig': 384}
API = 1


def require(condition, message):
    if not condition:
        raise ValueError(message)


def version(value):
    require(isinstance(value, str) and re.fullmatch(r'(?:0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2}', value, re.ASCII),
            'Use a stable major.minor.patch version.')
    return tuple(map(int, value.split('.')))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate(m):
    require(set(m) == {'app', 'version', 'models', 'updaterApi', 'minInstalled', 'notes', 'files'}
            and m['app'] == 'agbau-setup-gui' and type(m['updaterApi']) is int and m['updaterApi'] == API,
            'Incompatible app or updater version.')
    require(version(m['version']) > version(m['minInstalled']), 'Invalid upgrade range.')
    models = m['models']
    require(isinstance(models, list) and models and all(x in MODELS for x in models)
            and len(set(models)) == len(models), 'Invalid model list.')
    require(isinstance(m['notes'], str) and 0 < len(m['notes'].strip()) <= 4000, 'Invalid release notes.')
    require(isinstance(m['files'], dict) and set(m['files']) == set(FILES) and
            all(re.fullmatch('[a-f0-9]{64}', h) for h in m['files'].values()), 'Invalid GUI file list.')


def verify(raw, signature, key, model):
    require(0 < len(raw) <= LIMITS[META[0]] and len(signature) == LIMITS[META[1]], 'Invalid metadata size.')
    with tempfile.NamedTemporaryFile() as sig:
        sig.write(signature)
        sig.flush()
        result = subprocess.run(['openssl', 'dgst', '-sha256', '-verify', str(key), '-signature', sig.name],
                                input=raw, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
        require(result.returncode == 0, 'Release signature did not match this instrument’s key.')
    m = json.loads(raw.decode('utf-8'))
    validate(m)
    require(model in m['models'], 'This release does not support this instrument.')
    return m


def unpack(archive, target, key, model, expected=None):
    """Never extract paths supplied by a ZIP. Read only fixed, flat, regular files."""
    require(archive.stat().st_size <= MAX_BYTES, 'Update exceeds 12 MiB.')
    # Bound the central directory before zipfile allocates objects on a small Bela.
    # Our writer produces a single disk, no ZIP64 records and no comment.
    with archive.open('rb') as f:
        require(archive.stat().st_size >= 22, 'Incomplete ZIP.')
        f.seek(-22, 2)
        magic, disk, first, count, total, size, offset, comment = struct.unpack('<4s4H2LH', f.read(22))
        require(magic == b'PK\x05\x06' and disk == first == comment == 0 and
                count == total == len(FILES + META) and size <= 2048 and
                offset + size == f.tell() - 22, 'Invalid ZIP directory.')
    with zipfile.ZipFile(str(archive)) as z:
        entries = z.infolist()
        require(len(entries) == len(FILES + META) and set(z.namelist()) == set(FILES + META),
                'Missing, duplicate or unexpected archive entry.')
        for item in entries:
            require(item.orig_filename == item.filename and stat.S_ISREG(item.external_attr >> 16)
                    and not item.flag_bits & 1 and item.compress_type == zipfile.ZIP_STORED
                    and 0 < item.file_size == item.compress_size <= LIMITS.get(item.filename, MAX_BYTES),
                    'Unsafe archive entry.')
        require(sum(i.file_size for i in entries) <= MAX_BYTES, 'Oversized archive contents.')
        raw, signature = (z.read(n) for n in META)
        m = verify(raw, signature, key, model)
        require(expected is None or digest(raw) == expected, 'The release changed. Check again.')
        target.mkdir(mode=0o700)
        for name in FILES:
            data = z.read(name)
            require(digest(data) == m['files'][name], 'Damaged GUI file: ' + name)
            (target / name).write_bytes(data)
        (target / META[0]).write_bytes(raw)
        (target / META[1]).write_bytes(signature)
        return m
