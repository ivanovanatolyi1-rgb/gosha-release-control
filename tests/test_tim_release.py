import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import tim_release as t


class TimPublicReleaseTests(unittest.TestCase):
    def test_require_exact_owner_and_environment(self):
        def decisions(state,ident,env):
            return lambda *_:[dict(state=state,user={'id':ident},environments=[{'name':env}])]
        for fetch in (decisions('approved',t.release.OWNER_ID,'gosha-production'),
                      decisions('approved',99,'tim-production'),
                      decisions('rejected',t.release.OWNER_ID,'tim-production')):
            with self.assertRaises(ValueError):t.verify_owner(99,'fixture',fetch)
        t.verify_owner(99,'fixture',decisions('approved',t.release.OWNER_ID,'tim-production'))

    def test_signing_accepts_only_the_two_fixed_private_files(self):
        with self.assertRaises(ValueError):
            t.sign('a'*40,10,1,{'deploy/evil.sh':'b'*64},'fixture','ssh-ed25519 ABC')
