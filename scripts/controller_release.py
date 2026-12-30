"""Publish only the signed controller digest after an explicit owner approval.

This uses the existing protected production signer, but a separate namespace
and explicit manual workflow. Private source bytes never enter the public repo.
"""
import base64
import hashlib
import os
import re
import subprocess
import tempfile
from pathlib import Path

from scripts import release

NAMESPACE = 'gosha-controller-v1'
REF = 'refs/heads/release/gosha-controller'
PATH = 'deploy/pull/updater.py'
DIGEST = re.compile(r'[0-9a-f]{64}\Z')
MAX_SIZE = 512000


def controller_digest(sha, token, fetch=release.api):
    candidate, _ = release.discover(token, fetch)
    if candidate != sha:
        raise ValueError('Requested SHA is not the verified current merge')
    obj = fetch(f'repos/{release.PRIVATE}/contents/{PATH}?ref={sha}', token)
    if obj.get('type') != 'file' or obj.get('path') != PATH or obj.get('encoding') != 'base64':
        raise ValueError('Unexpected controller file metadata')
    size = obj.get('size')
    if type(size) is not int or not 0 < size <= MAX_SIZE:
        raise ValueError('Unexpected controller size')
    encoded = obj['content'].replace('\n', '')
    raw = base64.b64decode(encoded, validate=True)
    if len(raw) != size or hashlib.sha1(f'blob {size}\0'.encode() + raw).hexdigest() != obj.get('sha'):
        raise ValueError('Controller blob mismatch')
    if release.branch_head(token, fetch) != sha:
        raise ValueError('Development branch advanced during check')
    return hashlib.sha256(raw).hexdigest()


def manifest(sha, digest):
    if not release.SHA.fullmatch(sha) or not DIGEST.fullmatch(digest):
        raise ValueError('Invalid controller identity')
    return f'gosha-controller-v1\nmerge {sha}\nsha256 {digest}\n'.encode('ascii')


def sign(sha, digest, pem, public):
    proof = manifest(sha, digest)
    if not pem or not re.fullmatch(r'ssh-ed25519 [A-Za-z0-9+/]+=*', public):
        raise ValueError('Signing key not configured')
    with tempfile.TemporaryDirectory() as directory:
        key = Path(directory) / 'key'
        key.touch(mode=0o600)
        key.write_text(pem.rstrip('\n') + '\n')
        data = Path(directory) / 'controller.manifest'
        data.write_bytes(proof)
        def ssh(*args):
            return subprocess.run(['ssh-keygen', *args], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  check=True, timeout=15).stdout
        derived = b' '.join(ssh('-y', '-P', '', '-f', key).split()[:2]).decode('ascii')
        if derived != public:
            raise ValueError('Signing key mismatch')
        ssh('-Y', 'sign', '-f', key, '-n', NAMESPACE, data)
        signature = data.with_suffix('.manifest.sig').read_text(encoding='ascii')
    return {'manifest': proof.decode('ascii'), 'signature': signature}


def main():
    import sys
    try:
        if sys.argv[1:] == ['check']:
            sha = os.environ['REQUEST_SHA']
            digest = controller_digest(sha, os.environ['GOSHA_PRIVATE_CI_TOKEN'])
            with Path(os.environ['GITHUB_OUTPUT']).open('a') as output:
                output.write(f'sha={sha}\ndigest={digest}\n')
            print('Exact controller digest and private push CI verified')
        elif sys.argv[1:] == ['publish']:
            sha, digest = os.environ['TESTED_SHA'], os.environ['TESTED_DIGEST']
            if sha != os.environ['REQUEST_SHA']:
                raise ValueError('Approval and tested SHA differ')
            release.verify_approval(int(os.environ['CONTROL_RUN_ID']), os.environ['GH_TOKEN'])
            proof = sign(sha, digest, os.environ.pop('SIGNING_KEY', ''), os.environ['SIGNING_PUBLIC'])
            parent, _ = release.read_branch(REF, 'current.json')
            release.write_branch(REF, 'current.json', release.canonical(proof), parent)
            print('Controller signature published')
        else:
            raise ValueError('Expected check or publish')
    except (KeyError, ValueError, TypeError, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f'Controller release stopped ({type(exc).__name__})') from None


if __name__ == '__main__':
    main()
