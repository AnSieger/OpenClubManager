#!/usr/bin/env python3
"""Fetch the issuer's immutable, hash-pinned SEPA TVS at build time only."""
import hashlib
import io
import json
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

directory = Path(__file__).resolve().parent.parent / 'club' / 'schemas'
source = json.loads((directory / 'source.json').read_text())
target = directory / source['filename']
if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == source['sha256']:
    print('SEPA schema verified.')
else:
    with urlopen(source['url'], timeout=30) as response:
        archive = response.read(1024 * 1024 + 1)
    if len(archive) > 1024 * 1024:
        raise RuntimeError('Schema archive exceeds the expected size.')
    with ZipFile(io.BytesIO(archive)) as zipped:
        info = zipped.getinfo(source['filename'])
        if info.file_size > 512 * 1024:
            raise RuntimeError('Schema exceeds the expected size.')
        data = zipped.read(info)
    if hashlib.sha256(data).hexdigest() != source['sha256']:
        raise RuntimeError('SEPA schema checksum mismatch; refusing to install.')
    temporary = target.with_suffix('.download')
    temporary.write_bytes(data)
    temporary.replace(target)
    print('SEPA schema downloaded and verified.')
