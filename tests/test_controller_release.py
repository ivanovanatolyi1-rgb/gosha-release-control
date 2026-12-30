import base64
import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts import controller_release as cr


class ControllerReleaseTests(unittest.TestCase):
    sha = 'a' * 40
    raw = b'fixture controller\n'

    def file(self):
        return {'type': 'file', 'path': cr.PATH, 'encoding': 'base64', 'size': len(self.raw),
                'sha': hashlib.sha1(f'blob {len(self.raw)}\0'.encode() + self.raw).hexdigest(),
                'content': base64.b64encode(self.raw).decode()}

    def test_digest_checks_owner_merge_blob_and_stable_head(self):
        with patch.object(cr.release, 'discover', return_value=(self.sha, 1)), \
                patch.object(cr.release, 'branch_head', return_value=self.sha):
            self.assertEqual(cr.controller_digest(self.sha, 'fixture', Mock(return_value=self.file())),
                             hashlib.sha256(self.raw).hexdigest())
            for key, value in (('path', 'other'), ('sha', '0' * 40), ('size', 2), ('content', 'not-base64')):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    cr.controller_digest(self.sha, 'fixture', Mock(return_value={**self.file(), key: value}))
        with patch.object(cr.release, 'discover', return_value=('b' * 40, 1)), self.assertRaises(ValueError):
            cr.controller_digest(self.sha, 'fixture', Mock())
        with patch.object(cr.release, 'discover', return_value=(self.sha, 1)), \
                patch.object(cr.release, 'branch_head', return_value='b' * 40), self.assertRaises(ValueError):
            cr.controller_digest(self.sha, 'fixture', Mock(return_value=self.file()))

    def test_signed_manifest_exact_bytes_namespace_and_tamper(self):
        digest = hashlib.sha256(self.raw).hexdigest()
        with tempfile.TemporaryDirectory() as d:
            key, signers, sig = (Path(d) / n for n in ('key', 'signers', 'sig'))
            subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', key], check=True)
            public = ' '.join(key.with_suffix('.pub').read_text().split()[:2])
            proof = cr.sign(self.sha, digest, key.read_text(), public)
            self.assertEqual(proof['manifest'], f'gosha-controller-v1\nmerge {self.sha}\nsha256 {digest}\n')
            signers.write_text(f'gosha-controller-owner namespaces="gosha-controller-v1" {public}\n')
            sig.write_text(proof['signature'])
            def verify(namespace, data):
                return subprocess.run(['ssh-keygen', '-Y', 'verify', '-f', signers,
                                       '-I', 'gosha-controller-owner', '-n', namespace, '-s', sig],
                                      input=data, capture_output=True).returncode
            self.assertEqual(verify(cr.NAMESPACE, proof['manifest'].encode()), 0)
            self.assertNotEqual(verify(cr.NAMESPACE, proof['manifest'].encode()+b' '), 0)
            self.assertNotEqual(verify('gosha-release-v1', proof['manifest'].encode()), 0)
            with self.assertRaises(ValueError):
                cr.sign(self.sha, 'bad', key.read_text(), public)

    def test_no_sign_before_owner_approval(self):
        with patch.dict(cr.os.environ, {'TESTED_SHA': self.sha, 'REQUEST_SHA': self.sha,
                                       'TESTED_DIGEST': 'b'*64, 'CONTROL_RUN_ID': '1',
                                       'GH_TOKEN': 'fixture'}, clear=True), \
                patch('sys.argv', ['controller_release', 'publish']), \
                patch.object(cr.release, 'verify_approval', side_effect=ValueError), \
                patch.object(cr, 'sign') as sign, self.assertRaises(SystemExit):
            cr.main()
        sign.assert_not_called()
