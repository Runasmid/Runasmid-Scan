#!/usr/bin/env python3
# Copyright (C) 2026 Arne Otto
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a release with a fresh Heimdall checksum; no external dependencies."""
import argparse
import hashlib
import io
import re
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
NAME = 'runasmid-dev'
NOTICES = ('AUTHORS.md', 'BRANDING.md', 'COPYING', 'CREDITS.md',
           'THIRD-PARTY.md', 'LICENSE-DOCS.md')
VERSION = (ROOT / 'release' / 'VERSION').read_text(encoding='utf-8').strip()
if not re.fullmatch(r'\d+\.\d+-Beta-\d+', VERSION):
    raise ValueError('Invalid release/VERSION')

def zip_bytes(files):
    out = io.BytesIO()
    with ZipFile(out, 'w', compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in sorted(files.items()):
            # Fixed ZIP metadata for a repeatable build. Executable launcher and plug-in.
            info = ZipInfo(name, (2026, 12, 19, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = (0o100755 if name.endswith(('start.sh', '/runasmid-dev.py')) else 0o100644) << 16
            archive.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    result = out.getvalue()
    with ZipFile(io.BytesIO(result)) as archive:
        if archive.testzip() is not None or set(archive.namelist()) != set(files):
            raise ValueError('ZIP verification failed')
        if any(archive.read(k) != v for k, v in files.items()):
            raise ValueError('ZIP contents verification failed')
    return result

def build(output, test=False):
    # The installer maintains the exact payload whitelist.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / 'installer'))
    import runasmid_installer_dev51 as core
    source = ROOT / 'plugin' / NAME
    notices = {n: (ROOT / n).read_bytes() for n in NOTICES}
    notices['README.md'] = (ROOT / 'release' / 'README.md').read_bytes()
    heading = ('# RÚNASMID Scan ' + VERSION.replace('-Beta-', ' — Beta ')).encode('utf-8')
    if not notices['README.md'].startswith(heading):
        raise ValueError('Update release/README.md for the selected beta version')
    plugin = {k: (notices[k] if k in notices else (source / k).read_bytes())
              for k in sorted(core.PACKAGE_FILES)}
    for k, data in plugin.items():
        if k.endswith('.py'):
            compile(data, k, 'exec')
    payload = zip_bytes({NAME + '/' + k: v for k, v in plugin.items()})
    payload_hash = hashlib.sha256(payload).hexdigest()
    files = dict(notices)
    # Explicit allowlist prevents accidental inclusion of local backups or settings.
    for name in ('brand-dark.png', 'brand-light.png', 'credits-dark.svg',
                 'credits-light.svg', 'heimdall.py', 'live_guard.py',
                 'runasmid_installer_dev51.py', 'start.sh', 'status-error.svg'):
        files[name] = (ROOT / 'installer' / name).read_bytes()
    guard = files['heimdall.py'].decode('utf-8')
    guard, count = re.subn(r'(?m)^EXPECTED = "[0-9a-f]{64}"$',
                         f'EXPECTED = "{payload_hash}"', guard)
    if count != 1:
        raise ValueError('Cannot update the Heimdall checksum')
    compile(guard, 'heimdall.py', 'exec')
    files['heimdall.py'] = guard.encode('utf-8')
    files['Runasmid-Scan-2.0.zip'] = payload
    for lang in ('DE', 'EN'):
        for ext in ('pdf', 'odt'):
            name = f'Runasmid-Handbuch-{lang}-2.0.{ext}'
            files['docs/' + name] = (ROOT / 'docs' / name).read_bytes()
    package = zip_bytes(files)
    # Check the final bytes, not just a pre-build string.
    with ZipFile(io.BytesIO(package)) as archive:
        actual = hashlib.sha256(archive.read('Runasmid-Scan-2.0.zip')).hexdigest()
        expected = re.search(r'(?m)^EXPECTED = "([0-9a-f]{64})"$',
                             archive.read('heimdall.py').decode('utf-8'))[1]
        if actual != expected:
            raise ValueError('Final Heimdall checksum mismatch')
    if test:
        with tempfile.TemporaryDirectory(prefix='runasmid-build-test-') as tmp:
            archive = Path(tmp) / 'Runasmid-Scan-2.0.zip'
            archive.write_bytes(payload)
            core.test(archive)
    output.mkdir(parents=True, exist_ok=True)
    file = output / f'Runasmid-Scan-{VERSION}.zip'
    file.write_bytes(package)
    checksum = hashlib.sha256(package).hexdigest()
    file.with_suffix('.zip.sha256').write_text(f'{checksum}  {file.name}\n')
    print(f'Created {file}\nSHA-256: {checksum}\nHeimdall payload SHA-256: {payload_hash}')

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'dist')
    parser.add_argument('--test', action='store_true', help='Run the isolated installer tests')
    args = parser.parse_args()
    build(args.output, args.test)
