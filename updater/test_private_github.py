import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.request

import updater
from set_github_token import store_token


class PrivateGitHub(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.home_patch = patch.object(updater, 'HOME', self.home)
        self.home_patch.start()
        self.addCleanup(self.home_patch.stop)
        store_token('github_pat_test123', self.home)

    def test_token_permissions_and_symlinks(self):
        token = self.home / 'github-token'
        self.assertEqual(token.stat().st_mode & 0o777, 0o600)
        token.chmod(0o644)
        with self.assertRaises(ValueError):
            updater.github_token()
        token.unlink()
        token.symlink_to('/etc/passwd')
        with self.assertRaises(ValueError):
            updater.github_token()

    def test_authenticated_asset_download(self):
        requests = []
        class Opener:
            def open(self, request, timeout):
                requests.append(request)
                if request.full_url.endswith('/latest'):
                    return io.BytesIO(json.dumps({'assets': [
                        {'id': 42, 'name': 'manifest.json', 'state': 'uploaded'}
                    ]}).encode())
                return io.BytesIO(b'payload')
        with patch('updater.urllib.request.build_opener', return_value=Opener()):
            self.assertEqual(updater.fetch('owner/repo', 'manifest.json'), b'payload')
        self.assertEqual(requests[1].full_url, 'https://api.github.com/repos/owner/repo/releases/assets/42')
        self.assertEqual(requests[1].get_header('Authorization'), 'Bearer github_pat_test123')
        self.assertEqual(requests[1].get_header('Accept'), 'application/octet-stream')

    def test_redirect_does_not_forward_token(self):
        req = urllib.request.Request('https://api.github.com/repos/owner/repo/releases/assets/42')
        req.add_unredirected_header('Authorization', 'Bearer github_pat_test123')
        handler = updater.HTTPSOnly()
        redirected = handler.redirect_request(req, None, 302, '', {}, 'https://release-assets.githubusercontent.com/file')
        self.assertIsNone(redirected.get_header('Authorization'))
        for target in ('http://github.com/file', 'https://evil.example/file'):
            with self.assertRaises(ValueError):
                handler.redirect_request(req, None, 302, '', {}, target)


if __name__ == '__main__':
    unittest.main()
