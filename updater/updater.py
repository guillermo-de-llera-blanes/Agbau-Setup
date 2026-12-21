"""Local GUI updater. Only the independent systemd worker swaps the running app."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import urllib.error
from urllib.parse import urlparse, quote

from package_format import FILES, LIMITS, MAX_BYTES, META, MODELS, digest, require, unpack, verify, version

NODE = '/usr/bin/node'
HOME = Path(__file__).resolve().parent
APP = HOME.parent / 'agbau-app'
SLOTS = ('slot-a', 'slot-b', 'slot-c')
BACKEND = ('server.js', 'source-map.js')
TIMING = ('sample-timing.html', 'sample-timing.js', 'template-api.js', 'template-apply.js')


def save(path, obj):
    tmp = path.with_suffix('.new')
    with tmp.open('w') as f:
        json.dump(obj, f)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)
    if sys.platform == 'linux':
        fd = os.open(str(path.parent), os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def switch(target):
    link = HOME / 'next'
    if link.is_symlink():
        link.unlink()
    link.symlink_to(target)
    link.replace(APP)
    if sys.platform == 'linux':
        os.sync()


def systemctl(*args):
    subprocess.run(['systemctl'] + list(args), check=True, timeout=45, stdout=subprocess.DEVNULL)


def restart(slot):
    systemctl('restart', 'agbau-app.service')
    # Verify what Node actually serves, including the loaded slot and browser assets.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    m = read(slot / META[0])
    for attempt in range(15):
        try:
            with opener.open('http://127.0.0.1:3001/api/app-updates/health', timeout=2) as r:
                require(json.loads(r.read(1024).decode()) == {'slot': slot.name, 'version': m['version']},
                        'Wrong GUI process.')
            for name, expected in m['files'].items():
                with opener.open('http://127.0.0.1:3001/' + name, timeout=3) as r:
                    require(digest(r.read(MAX_BYTES + 1)) == expected, 'Incorrect served asset.')
            return
        except Exception:
            if attempt == 14:
                raise RuntimeError('GUI health check failed.')
            time.sleep(1)


class HTTPSOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlparse(newurl)
        require(target.scheme == 'https' and target.hostname and
                (target.hostname in ('github.com', 'api.github.com') or
                 target.hostname.endswith('.githubusercontent.com')),
                'Unexpected GitHub download redirect.')
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected:
            redirected.remove_header('Authorization')
        return redirected


def github_token():
    # The updater runs as root. Never put this file under the served app directory.
    path = HOME / 'github-token'
    try:
        fd = os.open(str(path), os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(fd, 'r') as f:
            info = os.fstat(f.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                    and not (info.st_mode & 0o077), 'GitHub token file permissions are unsafe.')
            token = f.read(1024).strip()
    except OSError:
        raise ValueError('GitHub access is not configured on this instrument.')
    require(re.fullmatch(r'github_pat_[A-Za-z0-9_]+', token), 'Invalid fine-grained GitHub token.')
    return token


def fetch(repo, name, tag='latest'):
    require(re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+', repo) and
            repo.split('/')[1] not in ('.', '..'), 'Invalid GitHub repository.')
    require(name in META or re.fullmatch(r'agbau-gui-[0-9.]+\.zip', name), 'Invalid release asset.')
    if tag != 'latest':
        version(tag)
    token = github_token()
    base = 'https://api.github.com/repos/' + repo + '/releases/'
    release_url = base + ('latest' if tag == 'latest' else 'tags/v' + quote(tag, safe=''))
    opener = urllib.request.build_opener(HTTPSOnly())
    def request(url, accept, limit):
        req = urllib.request.Request(url, headers={'Accept': accept, 'User-Agent': 'Agbau-Setup-Updater',
                                                   'X-GitHub-Api-Version': '2022-11-28'})
        # urllib does not copy unredirected headers to a redirected request.
        req.add_unredirected_header('Authorization', 'Bearer ' + token)
        with opener.open(req, timeout=20) as response:
            data = response.read(limit + 1)
        require(0 < len(data) <= limit, 'Unexpected GitHub response size.')
        return data
    limit = LIMITS.get(name, MAX_BYTES)
    try:
        release = json.loads(request(release_url, 'application/vnd.github+json', 2 * 1024 * 1024).decode('utf-8'))
        assets = [a for a in release.get('assets', []) if a.get('name') == name and a.get('state') == 'uploaded']
        require(len(assets) == 1 and type(assets[0].get('id')) is int, 'GitHub release asset is missing.')
        asset_url = base + 'assets/' + str(assets[0]['id'])
        return request(asset_url, 'application/octet-stream', limit)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise ValueError('GitHub denied access or the release was not found. Check the device token and repository.')
        raise ValueError('GitHub release request failed (HTTP ' + str(e.code) + ').')
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ValueError('Cannot reach the GitHub release. Check internet and clock, or choose the signed ZIP.')


def inspect_backend(app):
    files = BACKEND
    for name in ('header-control.js', 'storage-control.js', 'persistent-write.js',
                 'audio-apply.js', 'playback-settings.js', 'midi-routes.js'):
        if (app / name).exists():
            files += (name,)
    if any((app / name).exists() for name in TIMING):
        files += TIMING
    for name in files:
        require((app / name).is_file() and not (app / name).is_symlink(), 'Review missing or linked ' + name)
    server = (app / 'server.js').read_text(encoding='utf-8')
    anchor = 'const p = url.pathname;'
    require(server.count(anchor) == 1 and 'app-updates' not in server and
            ('template-api' in server) == ('template-api.js' in files), 'Review this server before bootstrap.')
    hook = '\n    if (p.indexOf("/api/app-updates") === 0) return agbauUpdates(req, res, p);'
    module = json.dumps(str(HOME / 'bridge.js'))
    patched = 'const agbauUpdates = require(' + module + ')(__dirname);\n' + server.replace(anchor, anchor + hook)
    return files, patched


class Updater:
    def __init__(self):
        self.config = read(HOME / 'config.json')
        self.model = self.config['model']
        self.key = HOME / 'public.pem'
        self.path = HOME / 'state.json'
        self.archive = HOME / 'candidate.zip'
        self.state = read(self.path) if self.path.exists() else {}

    def commit(self, **changes):
        state = dict(self.state, **changes)
        save(self.path, state)
        self.state = state

    def status(self):
        result = dict(model=self.model, online=bool(self.config['repo']), busy=bool(self.state.get('pending')),
                      message=self.state.get('message', ''), candidate=self.state.get('candidate'))
        for field in ('current', 'previous'):
            slot = self.state.get(field)
            if slot:
                result[field] = read(HOME / slot / META[0])['version']
        return result

    def compatible(self, m):
        installed = version(self.status().get('current', '0.0.0'))
        require(installed >= version(m['minInstalled']), 'An intermediate GUI release is required.')
        return version(m['version']) > installed

    def check(self, upload):
        self.commit(candidate=None, message='')
        if upload:
            require(shutil.disk_usage(str(HOME)).free > 3 * MAX_BYTES, 'Insufficient disk space.')
            data = sys.stdin.buffer.read(MAX_BYTES + 1)
            require(0 < len(data) <= MAX_BYTES, 'Invalid file size.')
            self.archive.write_bytes(data)
            with tempfile.TemporaryDirectory(dir=str(HOME)) as tmp:
                stage = Path(tmp) / 'gui'
                m = unpack(self.archive, stage, self.key, self.model)
                raw = (stage / META[0]).read_bytes()
        else:
            repo = self.config['repo']
            require(repo, 'Choose the signed ZIP downloaded by an authorized user.')
            raw, sig = (fetch(repo, n) for n in META)
            m = verify(raw, sig, self.key, self.model)
        if not self.compatible(m):
            self.commit(message='No newer compatible version in this release.')
            return
        self.commit(candidate=dict(version=m['version'], notes=m['notes'], id=digest(raw), upload=upload))

    def queue(self, action, expected):
        if action == 'install':
            c = self.state.get('candidate')
            require(c and c['id'] == expected, 'Release changed. Check again.')
        else:
            require(expected and self.status().get('previous') == expected, 'Previous version changed.')
        self.commit(pending=action, message='Preparing GUI update…')
        try:
            systemctl('start', 'agbau-gui-update.service')
        except Exception:
            self.commit(pending=None, message='Could not start the update worker.')
            raise

    def prepare(self, target, archive, expected=None):
        require(shutil.disk_usage(str(HOME)).free > 2 * MAX_BYTES, 'Insufficient disk space.')
        if target.exists():
            shutil.rmtree(str(target))
        m = unpack(archive, target, self.key, self.model, expected)
        require(self.compatible(m), 'Install requires a newer version.')
        for name in self.config['backend']:
            shutil.copyfile(str(HOME / 'backend' / name), str(target / name))
        if sys.platform == 'linux':
            os.sync()

    def validate_slot(self, target):
        m = verify((target / META[0]).read_bytes(), (target / META[1]).read_bytes(), self.key, self.model)
        for name in FILES:
            require(digest((target / name).read_bytes()) == m['files'][name], 'Backup GUI failed verification.')
        for name in self.config['backend']:
            require((target / name).read_bytes() == (HOME / 'backend' / name).read_bytes(), 'Backup server changed.')

    def rollback(self, reason):
        old = self.state.get('current')
        if old:
            switch(HOME / old)
            # A crashing candidate can exhaust systemd's start limit.
            systemctl('reset-failed', 'agbau-app.service')
            restart(HOME / old)
        elif (HOME / 'legacy').exists():
            if APP.is_symlink():
                APP.unlink()
            (HOME / 'legacy').rename(APP)
            systemctl('reset-failed', 'agbau-app.service')
            systemctl('restart', 'agbau-app.service')
        self.commit(pending=None, candidate=None, message=reason + ' Restored the original GUI.')

    def activate(self, slot):
        old = self.state.get('current')
        self.commit(pending='switching', message='Restarting Agbau Setup…')
        try:
            if not old:
                APP.rename(HOME / 'legacy')
            switch(HOME / slot)
            restart(HOME / slot)
            self.commit(current=slot, previous=old, pending=None, candidate=None,
                        message='')
        except Exception:
            self.rollback('Update failed.')
            raise

    def work(self):
        action = self.state.get('pending')
        if not action:
            return
        if action == 'preparing':
            self.commit(pending=None, candidate=None, message='Interrupted before installation. Check again.')
            return
        if action == 'switching':
            self.rollback('Interrupted update.')
            return
        self.commit(pending='preparing')
        try:
            current, previous = self.state['current'], self.state.get('previous')
            require(current in SLOTS and APP.is_symlink() and APP.resolve() == HOME / current,
                    'Unexpected current app directory.')
            self.validate_slot(HOME / current)
            if action == 'restore':
                require(previous in SLOTS, 'No previous GUI.')
                slot = previous
                self.validate_slot(HOME / slot)
            else:
                require(action == 'install', 'Unknown update action.')
                slot = next(x for x in SLOTS if x not in (current, previous))
                c = self.state['candidate']
                require(shutil.disk_usage(str(HOME)).free > 3 * MAX_BYTES, 'Insufficient disk space.')
                if not c['upload']:
                    v = c['version']
                    version(v)
                    self.archive.write_bytes(fetch(self.config['repo'], 'agbau-gui-' + v + '.zip', v))
                self.prepare(HOME / slot, self.archive, c['id'])
        except Exception as e:
            self.commit(pending=None, candidate=None, message='GUI unchanged. ' + str(e))
            raise
        self.activate(slot)


def bootstrap(a):
    require(APP.is_dir() and not APP.is_symlink() and not (HOME / 'state.json').exists()
            and not (HOME / 'legacy').exists(), 'Expected the original, unmanaged hosted app.')
    files, server = inspect_backend(APP)
    repo = a.repository or ''
    require(not repo or re.fullmatch('[A-Za-z0-9-]+/[A-Za-z0-9_.-]+', repo), 'Invalid owner/repository.')
    backend = HOME / 'backend'
    backend.mkdir(exist_ok=True)
    for name in files:
        if name == 'server.js':
            (backend / name).write_text(server, encoding='utf-8')
        else:
            shutil.copyfile(str(APP / name), str(backend / name))
    subprocess.run([NODE, '--check', str(backend / 'server.js')], check=True)
    save(HOME / 'config.json', dict(model=a.model, repo=repo, backend=files))
    u = Updater()
    u.prepare(HOME / SLOTS[0], a.archive)
    u.activate(SLOTS[0])


def run_main():
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=['bootstrap', 'status', 'check', 'upload', 'install', 'restore', 'work'])
    p.add_argument('--model', choices=MODELS)
    p.add_argument('--repository')
    p.add_argument('--archive', type=Path)
    p.add_argument('--expected')
    a = p.parse_args()
    os.umask(0o077)
    if a.action == 'status':
        return Updater().status()
    with (HOME / 'lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if a.action == 'work' else fcntl.LOCK_NB))
        except BlockingIOError:
            raise ValueError('Another update is in progress.')
        if a.action == 'bootstrap':
            bootstrap(a)
            return Updater().status()
        if not (HOME / 'state.json').exists() and a.action == 'work':
            return {}
        u = Updater()
        if a.action == 'work':
            u.work()
        else:
            require(not u.state.get('pending'), 'Another update is in progress.')
            if a.action in ('check', 'upload'):
                u.check(a.action == 'upload')
            else:
                u.queue(a.action, a.expected)
        return u.status()


@contextmanager
def storage_window():
    helper = '/usr/local/sbin/agbau-write-window'
    if not os.path.exists(helper):
        yield
        return
    mode = None
    for attempt in range(120):
        try:
            mode = subprocess.check_output([helper, 'open', str(os.getpid())],
                                           stderr=subprocess.PIPE).decode().strip()
            break
        except subprocess.CalledProcessError:
            if not os.path.exists('/run/agbau-write-window') or attempt == 119:
                raise
            time.sleep(1)
    require(mode in ('managed', 'unmanaged'), 'Unexpected storage state.')
    try:
        yield
    finally:
        if mode == 'managed':
            subprocess.check_call([helper, 'close'])


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else ''
    if action == 'status':
        return run_main()
    if action == 'work' and not (HOME / 'state.json').exists():
        return {}
    if action == 'work' and not read(HOME / 'state.json').get('pending'):
        return {}
    with storage_window():
        return run_main()


if __name__ == '__main__':
    try:
        print(json.dumps(main()))
    except Exception as e:
        print(json.dumps(dict(error=str(e) if isinstance(e, ValueError) else 'Update failed. Check the service journal.')))
        raise
