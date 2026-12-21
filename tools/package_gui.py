"""Sign the GUI files in gui/ for an Agbau updater release."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import tempfile
from package_format import FILES
from release import package

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('version')
parser.add_argument('--models', nargs='+', required=True, choices=['agbau-1', 'agbau-2', 'baby'])
parser.add_argument('--minimum', default='0.0.0')
parser.add_argument('--key', required=True, type=Path)
parser.add_argument('--public', required=True, type=Path)
parser.add_argument('--notes', required=True, type=Path)
parser.add_argument('--out', required=True, type=Path)
args = parser.parse_args()
with tempfile.TemporaryDirectory() as temporary:
    stage = Path(temporary)
    for name in FILES:
        shutil.copyfile(str(root / 'gui' / name), str(stage / name))
    index = (stage / 'index.html').read_text(encoding='utf-8')
    for name in ('app.js', 'app.css'):
        checksum = hashlib.sha256((stage / name).read_bytes()).hexdigest()[:12]
        index = re.sub(re.escape('/' + name) + r'(?:\?v=[a-zA-Z0-9]+)?',
                       '/' + name + '?v=' + checksum, index)
    (stage / 'index.html').write_text(index, encoding='utf-8')
    print(package(stage, args.out, args.key, args.public, args.version,
                  args.models, args.minimum, args.notes.read_text(encoding='utf-8')))
