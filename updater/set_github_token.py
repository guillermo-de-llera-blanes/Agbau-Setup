"""Run interactively as root on the Bela to install or rotate its read-only token."""
import getpass
import os
from pathlib import Path
import re
import sys
import tempfile

from updater import HOME, storage_window


def store_token(token, directory):
    if not re.fullmatch(r'github_pat_[A-Za-z0-9_]+', token):
        raise ValueError('Expected a fine-grained GitHub token.')
    fd, name = tempfile.mkstemp(prefix='.github-token-', dir=str(directory))
    try:
        with os.fdopen(fd, 'w') as f:
            f.write(token + '\n')
            f.flush()
            os.fsync(f.fileno())
        os.chmod(name, 0o600)
        os.replace(name, str(directory / 'github-token'))
    finally:
        if os.path.exists(name):
            os.unlink(name)


if __name__ == '__main__':
    if os.geteuid() != 0 or not sys.stdin.isatty():
        sys.exit('Run as root in an interactive terminal.')
    token = getpass.getpass('Fine-grained GitHub token (hidden): ').strip()
    try:
        with storage_window():
            store_token(token, HOME)
    except (ValueError, OSError):
        sys.exit('Token could not be stored. Check permissions and format.')
    print('GitHub access saved. The token was not displayed.')
