"""Inspect APK ZIP payloads or wrap already-signed splits in a verified XAPK."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import zipfile

if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inspect(path):
    path = path.resolve(strict=True)
    with zipfile.ZipFile(path) as apk:
        names = apk.namelist()
        if len(names) != len(set(names)):
            raise ValueError(f'Duplicate ZIP entries: {path}')
        if 'AndroidManifest.xml' not in names:
            raise ValueError(f'Not an APK: {path}')
        bad = apk.testzip()
        if bad:
            raise ValueError(f'ZIP CRC failure: {path}: {bad}')
        libraries = [n for n in names if n.startswith('lib/') and n.endswith('.so')]
        dex = []
        for name in names:
            if name.endswith('.dex'):
                with apk.open(name) as stream:
                    header = stream.read(8)
                dex.append({'entry': name, 'header': repr(header)})
        return {
            'file': str(path), 'bytes': path.stat().st_size, 'sha256': digest(path),
            'abis': sorted({n.split('/')[1] for n in libraries if len(n.split('/')) == 3}),
            'native_library_count': len(libraries),
            'unity_libraries': sorted(n for n in libraries if n.rsplit('/', 1)[-1]
                                      in ('libmain.so', 'libunity.so', 'libil2cpp.so')),
            'dex': dex,
            'signature_verified': False,
            'notice': 'ZIP inspection only; verify binary manifest, split dependencies and certificates separately.',
        }


def pack(args):
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+', args.package):
        raise ValueError('Invalid Android package name')
    if args.version_code < 1 or args.min_sdk < 1 or args.target_sdk < args.min_sdk:
        raise ValueError('Invalid version code or SDK range')
    entries = [('base', args.base.resolve(strict=True), args.package + '.apk')]
    ids = {'base'}
    paths = {entries[0][1]}
    for spec in args.split:
        split_id, separator, raw_path = spec.partition('=')
        if not separator or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', split_id):
            raise ValueError('Use --split ID=path with a safe, verified split ID')
        source = Path(raw_path).resolve(strict=True)
        if split_id in ids or source in paths:
            raise ValueError('Duplicate split ID or input path')
        ids.add(split_id)
        paths.add(source)
        entries.append((split_id, source, split_id + '.apk'))
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f'Refusing to overwrite: {output}')
    if not output.parent.is_dir() or output.suffix.lower() != '.xapk':
        raise ValueError('Use an existing output directory and the .xapk extension')
    reports = [inspect(source) for _, source, _ in entries]
    manifest = {
        'xapk_version': 2, 'package_name': args.package, 'name': args.name,
        'version_code': str(args.version_code), 'version_name': args.version_name,
        'min_sdk_version': str(args.min_sdk), 'target_sdk_version': str(args.target_sdk),
        'split_configs': [sid for sid, _, _ in entries if sid != 'base'],
        'total_size': sum(report['bytes'] for report in reports),
        'split_apks': [{'file': name, 'id': sid} for sid, _, name in entries],
    }
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_STORED) as archive:
        archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
        for _, source, name in entries:
            archive.write(source, name)
    with zipfile.ZipFile(output) as archive:
        if archive.testzip() is not None:
            raise ValueError('XAPK CRC check failed')
        if set(archive.namelist()) != {'manifest.json', *(name for _, _, name in entries)}:
            raise ValueError('Unexpected XAPK entries')
        for (_, source, name), report in zip(entries, reports):
            with archive.open(name) as stream:
                inner = hashlib.file_digest(stream, 'sha256').hexdigest()
            if inner != report['sha256'] or digest(source) != inner:
                raise ValueError(f'Input or archived APK changed: {source}')
    return {
        'file': str(output), 'bytes': output.stat().st_size, 'sha256': digest(output),
        'inner_apk_hashes_unchanged': True, 'signature_verified': False,
        'device_install_verified': False, 'inputs': reports,
        'notice': 'Use an XAPK-aware installer or adb install-multiple; do not rename to .apk.',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    check = commands.add_parser('inspect', help='Read-only ZIP and native-library inventory')
    check.add_argument('apks', nargs='+', type=Path)
    bundle = commands.add_parser('pack', help='Wrap a verified, same-signed APK set without modifying it')
    bundle.add_argument('--base', required=True, type=Path)
    bundle.add_argument('--split', required=True, action='append', help='Verified split ID=APK path')
    bundle.add_argument('--package', required=True)
    bundle.add_argument('--version-code', required=True, type=int)
    bundle.add_argument('--version-name', required=True)
    bundle.add_argument('--min-sdk', required=True, type=int)
    bundle.add_argument('--target-sdk', required=True, type=int)
    bundle.add_argument('--name', required=True)
    bundle.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        result = [inspect(path) for path in args.apks] if args.command == 'inspect' else pack(args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        print(f'ERROR: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
