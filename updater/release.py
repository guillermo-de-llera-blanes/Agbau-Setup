"""Build in a clean directory. Signing keys never go to the instrument or release."""
import argparse
import json
from pathlib import Path
import stat
import subprocess
import tempfile
import zipfile

from package_format import API, FILES, META, MODELS, digest, require, unpack, validate, version


def package(source, out, private, public, number, models, minimum, notes):
    version(number)
    contents = {}
    for name in FILES:
        path = source / name
        require(path.is_file() and not path.is_symlink(), 'Missing or linked asset: ' + name)
        contents[name] = path.read_bytes()
    m = dict(app='agbau-setup-gui', version=number, models=models, minInstalled=minimum,
             updaterApi=API, notes=notes.strip(), files={k: digest(v) for k, v in contents.items()})
    validate(m)
    raw = (json.dumps(m, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()
    contents[META[0]] = raw
    contents[META[1]] = subprocess.run(['openssl', 'dgst', '-sha256', '-sign', str(private)],
                                       input=raw, stdout=subprocess.PIPE, check=True).stdout
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / ('agbau-gui-' + number + '.zip')
        with zipfile.ZipFile(str(archive), 'x') as z:
            for name, data in contents.items():
                entry = zipfile.ZipInfo(name)
                entry.create_system = 3
                entry.external_attr = (stat.S_IFREG | 0o644) << 16
                z.writestr(entry, data)
        unpack(archive, Path(tmp) / 'test', public, models[0])
        out.mkdir(parents=True)
        for name in META:
            (out / name).write_bytes(contents[name])
        (out / archive.name).write_bytes(archive.read_bytes())
        return out / archive.name


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('version')
    p.add_argument('--models', nargs='+', choices=MODELS, required=True)
    p.add_argument('--minimum', default='0.0.0')
    for flag in ('notes', 'key', 'public', 'out'):
        p.add_argument('--' + flag, type=Path, required=True)
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp)
        subprocess.run(['node', str(Path(__file__).resolve().parents[1] / 'build.cjs'), '--gui', tmp], check=True)
        print(package(source, a.out, a.key, a.public, a.version, a.models, a.minimum,
                      a.notes.read_text(encoding='utf-8')))
