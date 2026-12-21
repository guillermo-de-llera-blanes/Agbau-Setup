"""Run with python3 -B -m unittest -v. Never contacts a device or GitHub."""
import argparse
import io
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import zipfile

import updater as u
from package_format import FILES, META, digest, unpack
from release import package


class Updates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / 'opt' / 'agbau-updater'
        self.home.mkdir(parents=True)
        self.app = self.home.parent / 'agbau-app'
        self.app.mkdir()
        self.projects = self.root / 'root/Bela/projects/My band'
        self.projects.mkdir(parents=True)
        for name in ('song.wav', 'agbau-app-config.json', 'render.cpp', 'sample-template.json'):
            (self.projects / name).write_bytes(b'unique user data ' + name.encode())
        self.snapshot = self.project_hashes()
        for name in u.BACKEND + u.TIMING:
            (self.app / name).write_text('// template-api\nconst p = url.pathname;')
        self.source = self.root / 'gui'
        self.source.mkdir()
        for name in FILES + ('server.js', 'private.key', 'demo.wav', 'firmware.hex', 'previous.js'):
            (self.source / name).write_bytes(name.encode())
        self.private = self.root / 'test.key'
        self.public = self.home / 'public.pem'
        subprocess.run(['openssl', 'genrsa', '-out', str(self.private), '3072'], check=True, stderr=subprocess.PIPE)
        subprocess.run(['openssl', 'pkey', '-in', str(self.private), '-pubout', '-out', str(self.public)], check=True)
        self.first = self.make('1.0.0')
        (self.source / 'app.js').write_text('second release')
        self.second = self.make('1.0.1')
        for name, value in [('HOME', self.home), ('APP', self.app)]:
            m = patch.object(u, name, value)
            m.start()
            self.addCleanup(m.stop)
        for name in ('systemctl', 'restart'):
            m = patch.object(u, name)
            setattr(self, name, m.start())
            self.addCleanup(m.stop)
        with patch.object(u, 'NODE', shutil.which('node')):
            u.bootstrap(argparse.Namespace(model='agbau-1', repository='test/example', archive=self.first))

    def make(self, number, models=None, minimum='0.0.0'):
        return package(self.source, self.root / number, self.private, self.public, number,
                       models or list(u.MODELS), minimum, 'Test release')

    def project_hashes(self):
        return {p.name: digest(p.read_bytes()) for p in self.projects.iterdir()}

    def tearDown(self):
        self.assertEqual(self.snapshot, self.project_hashes())
        self.assertTrue((self.home / 'legacy/server.js').is_file())
        for name in u.TIMING:
            self.assertEqual((self.app / name).read_bytes(), (self.home / 'legacy' / name).read_bytes())

    def upload(self, archive):
        with patch('updater.sys.stdin') as stdin:
            stdin.buffer = io.BytesIO(archive.read_bytes())
            u.Updater().check(True)

    def queue(self):
        obj = u.Updater()
        obj.queue('install', obj.status()['candidate']['id'])
        self.systemctl.assert_called_with('start', 'agbau-gui-update.service')

    def test_online_install_restore_and_replay(self):
        def fetch(repo, name, tag='latest'):
            self.assertEqual(repo, 'test/example')
            self.assertEqual(tag, 'latest' if name in META else '1.0.1')
            return (self.second.parent / name).read_bytes()
        with patch('updater.fetch', fetch):
            u.Updater().check(False)
            self.queue()
            u.Updater().work()
        self.assertEqual(u.Updater().status()['current'], '1.0.1')
        self.assertEqual((self.app / 'app.js').read_text(), 'second release')
        self.upload(self.first)
        self.assertIsNone(u.Updater().status()['candidate'])
        u.Updater().queue('restore', '1.0.0')
        u.Updater().work()
        self.assertEqual((self.app / 'app.js').read_text(), 'app.js')
        self.assertEqual(u.Updater().status()['previous'], '1.0.1')

    def test_failed_restart_and_power_interruption(self):
        self.upload(self.second)
        self.queue()
        self.restart.side_effect = [RuntimeError('bad response'), None]
        with self.assertRaises(RuntimeError):
            u.Updater().work()
        self.assertEqual(self.app.resolve(), self.home / 'slot-a')
        self.assertIn('Restored', u.Updater().status()['message'])
        self.restart.side_effect = None
        u.Updater().commit(pending='switching')
        u.switch(self.home / 'slot-b')
        u.Updater().work()
        self.assertEqual(self.app.resolve(), self.home / 'slot-a')
        self.assertFalse(u.Updater().status()['busy'])

    def test_candidate_replaced_and_wrong_confirmation(self):
        self.upload(self.second)
        with self.assertRaises(ValueError):
            u.Updater().queue('install', 'wrong')
        self.queue()
        shutil.copyfile(self.first, self.home / 'candidate.zip')
        with self.assertRaisesRegex(ValueError, 'changed'):
            u.Updater().work()
        self.assertEqual(self.restart.call_count, 1)

    def test_incompatible_and_wrong_key(self):
        with self.assertRaisesRegex(ValueError, 'model|instrument'):
            self.upload(self.make('1.1.0', ['baby']))
        with self.assertRaisesRegex(ValueError, 'intermediate'):
            self.upload(self.make('2.0.0', minimum='1.5.0'))
        self.public.write_text('invalid key')
        with self.assertRaisesRegex(ValueError, 'signature'):
            self.upload(self.second)

    def test_flat_allowlist_and_tampering(self):
        with zipfile.ZipFile(str(self.second)) as z:
            self.assertEqual(set(z.namelist()), set(FILES + META))
            contents = {name: z.read(name) for name in z.namelist()}
        for i, change in enumerate(('../outside', '/etc/hosts', 'a\\b', 'link', 'manifest.json', 'manifest.sig', 'app.js', 'duplicate')):
            bad = self.root / 'bad.zip'
            with zipfile.ZipFile(str(bad), 'w') as z:
                for name, data in contents.items():
                    entry = zipfile.ZipInfo(name)
                    entry.external_attr = (stat.S_IFREG | 0o644) << 16
                    if name == 'index.html':
                        if i < 3:
                            entry.filename = change
                        if change == 'link':
                            entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                    z.writestr(entry, data + b'!' if change == name else data)
                if change == 'duplicate':
                    with self.assertWarns(UserWarning):
                        z.writestr('app.js', b'extra')
            with self.subTest(case=change), self.assertRaises(ValueError):
                unpack(bad, self.root / ('out' + str(i)), self.public, 'agbau-1')
        self.assertFalse((self.root / 'outside').exists())

    def test_interruption_before_switch(self):
        u.Updater().commit(pending='preparing')
        u.Updater().work()
        self.assertFalse(u.Updater().status()['busy'])
        self.assertEqual(self.restart.call_count, 1)

    def test_corrupt_restore_refused(self):
        self.upload(self.second)
        self.queue()
        u.Updater().work()
        (self.home / 'slot-a/app.js').write_bytes(b'broken')
        u.Updater().queue('restore', '1.0.0')
        with self.assertRaisesRegex(ValueError, 'verification'):
            u.Updater().work()
        self.assertEqual(u.Updater().status()['current'], '1.0.1')

    def test_service_scope(self):
        with patch('updater.urllib.request.build_opener') as opener, patch('updater.time.sleep'):
            opener.return_value.open.side_effect = OSError('down')
            with self.assertRaisesRegex(RuntimeError, 'health'):

                REAL_RESTART(self.app.resolve())
        self.systemctl.assert_called_once_with('restart', 'agbau-app.service')


REAL_RESTART = u.restart
