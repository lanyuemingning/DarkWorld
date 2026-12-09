"""Generic: rename an APK set's package (manifest + resources.arsc), align, re-sign all APKs, audit.

Usage:
  python repack_rename.py --old OLD.PKG --new NEW.PKG --out OUTDIR \
      --apk base=path/base.apk --apk config.arm=path/split.apk \
      --uber-signer uber-apk-signer.jar --keystore app.jks --cred-file creds.txt \
      [--expected-cert SHA256] [--replace-entry classes7.dex=path/to/new.dex]

creds.txt: three lines (alias, store password, key password); piped to the signer via stdin only.
Needs: java on PATH, SafeSign.java + axml_tools.py next to this script.
"""
import argparse, copy, hashlib, io, json, os, shutil, struct, subprocess, sys, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from axml_tools import patch_manifest, parse_manifest  # noqa: E402

SIG = ('META-INF/MANIFEST.MF',)


def is_sig(n):
    import re
    return bool(re.fullmatch(r'META-INF/(?:MANIFEST\.MF|[^/]+\.(?:SF|RSA|DSA|EC)|SIG-[^/]+)', n, re.I))


def sha(p):
    with open(p, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def patch_arsc(data, old, new):
    kind, header, size = struct.unpack_from('<HHI', data)
    assert kind == 2 and size == len(data), 'not a resource table'
    off, pkgs = header, []
    while off < len(data):
        k, h, s = struct.unpack_from('<HHI', data, off)
        if k == 0x200:
            name = data[off + 12:off + 268].decode('utf-16-le').split('\0')[0]
            pkgs.append((off + 12, name))
        off += s
    if len(pkgs) != 1 or pkgs[0][1] != old:
        raise ValueError(f'unexpected arsc packages: {pkgs}')
    enc = new.encode('utf-16-le')
    assert len(enc) <= 254
    out = bytearray(data)
    out[pkgs[0][0]:pkgs[0][0] + 256] = enc.ljust(256, b'\0')
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--old', required=True)
    ap.add_argument('--new', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--apk', action='append', required=True, help='id=path (repeat)')
    ap.add_argument('--uber-signer', required=True)
    ap.add_argument('--keystore', required=True)
    ap.add_argument('--cred-file', required=True)
    ap.add_argument('--expected-cert')
    ap.add_argument('--replace-entry', action='append', default=[], help='entry=path, applied to base only')
    a = ap.parse_args()
    out = Path(a.out)
    if out.exists():
        raise SystemExit('refusing to overwrite ' + str(out))
    for d in ('unsigned', 'aligned', 'signed', 'tmp'):
        (out / d).mkdir(parents=True)
    apks = dict(x.split('=', 1) for x in a.apk)
    repl = {k: Path(v).read_bytes() for k, v in (x.split('=', 1) for x in a.replace_entry)}
    first = next(iter(apks))
    with zipfile.ZipFile(a.uber_signer) as j:
        names = [n for n in j.namelist() if 'zipalign' in n and n.endswith('.exe')]
        za = out / 'zipalign.exe'
        za.write_bytes(j.read(names[0]))
    for sid, src in apks.items():
        with zipfile.ZipFile(src) as s, zipfile.ZipFile(out / 'unsigned' / (sid + '.apk'), 'x') as t:
            for e in s.infolist():
                if is_sig(e.filename):
                    continue
                d = s.read(e.filename)
                if e.filename == 'AndroidManifest.xml':
                    d, _ = patch_manifest(d, a.old, a.new)
                elif e.filename == 'resources.arsc':
                    d = patch_arsc(d, a.old, a.new)
                elif sid == first and e.filename in repl:
                    d = repl[e.filename]
                t.writestr(copy.copy(e), d)
        subprocess.run([str(za), '-p', '4', out / 'unsigned' / (sid + '.apk'), out / 'aligned' / (sid + '.apk')], check=True, capture_output=True)
    env = dict(os.environ)
    if a.expected_cert:
        env['EXPECTED_CERT_SHA256'] = a.expected_cert
    cp = [shutil.which('java'), f'-Djava.io.tmpdir={out / "tmp"}', '-cp', a.uber_signer, str(HERE / 'SafeSign.java')]
    cmd = cp + ['sign', a.keystore]
    for sid in apks:
        cmd += [str(out / 'aligned' / (sid + '.apk')), str(out / 'signed' / (sid + '.apk'))]
    r = subprocess.run(cmd, input=Path(a.cred_file).read_bytes(), capture_output=True, env=env)
    if r.returncode:
        raise SystemExit('signing failed (details suppressed)')
    report = {}
    for sid, src in apks.items():
        fin = out / 'signed' / (sid + '.apk')
        v = json.loads(subprocess.run(cp + ['verify', str(fin)], capture_output=True, env=env, check=True).stdout)
        assert v['verified']
        subprocess.run([str(za), '-c', '-p', '-v', '4', str(fin)], check=True, capture_output=True)
        with zipfile.ZipFile(src) as o, zipfile.ZipFile(fin) as n:
            skip = lambda x: is_sig(x) or x == 'stamp-cert-sha256'
            on, nn = {x for x in o.namelist() if not skip(x)}, {x for x in n.namelist() if not skip(x)}
            assert n.testzip() is None and on == nn, (sorted(on ^ nn))
            changed = sorted(x for x in on if o.read(x) != n.read(x))
            allowed = {'AndroidManifest.xml', 'resources.arsc', *repl}
            assert set(changed) <= allowed, changed
        assert any(x['tag'] == 'manifest' and x['name'] == 'package' and x['value'] == a.new
                   for x in parse_manifest(zipfile.ZipFile(fin).read('AndroidManifest.xml')))
        report[sid] = {'sha256': sha(fin), 'signature': v, 'changed': changed}
    (out / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    if sys.platform == 'win32':
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    main()
