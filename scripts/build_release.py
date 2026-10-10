#!/usr/bin/env python3
"""Package committed sources with a fixed registry image; never include local secrets."""
import argparse
import hashlib
import io
import json
import re
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build_release(version, image, output, root=ROOT):
    if not re.fullmatch(r'v\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?', version):
        raise ValueError('Release-Tag muss vMAJOR.MINOR.PATCH entsprechen.')
    if not re.fullmatch(r'[a-z0-9][a-z0-9./:_-]*@sha256:[a-f0-9]{64}', image):
        raise ValueError('Ein festes Registry-Image mit SHA-256-Digest ist erforderlich.')
    sources = subprocess.run(['git', 'archive', '--format=tar', 'HEAD'], cwd=root, capture_output=True, check=True).stdout
    output.mkdir(parents=True, exist_ok=True)
    prefix = f'OpenClubManager-{version}'
    target = output / f'{prefix}.tar.gz'
    with tarfile.open(fileobj=io.BytesIO(sources), mode='r:') as source, tarfile.open(target, 'w:gz') as package:
        for member in source.getmembers():
            path = Path(member.name)
            if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                continue
            if any(part in ('.git', '.ocm', '.venv', 'backups', 'secrets', 'release-assets') for part in path.parts):
                continue
            if path.name.startswith('.env') and path.name not in ('.env.example', '.env.production.example'):
                continue
            if path.suffix in ('.sqlite3', '.zip') or member.name == 'release.json':
                continue
            data = source.extractfile(member) if member.isfile() else None
            member.name = prefix + '/' + member.name
            package.addfile(member, data)
        metadata = json.dumps({'version': version, 'image': image}, indent=2).encode() + b'\n'
        info = tarfile.TarInfo(prefix + '/release.json')
        info.mode, info.size = 0o644, len(metadata)
        package.addfile(info, io.BytesIO(metadata))
    checksum = hashlib.sha256(target.read_bytes()).hexdigest()
    (output / (target.name + '.sha256')).write_text(checksum + '  ' + target.name + '\n')
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True)
    parser.add_argument('--image', required=True)
    parser.add_argument('--output', type=Path, default=ROOT / 'release-assets')
    args = parser.parse_args()
    try:
        print(build_release(args.version, args.image, args.output))
    except ValueError as error:
        parser.error(str(error))
