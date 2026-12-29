import importlib.util
import sys
import unittest
from unittest.mock import patch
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

    def test_scheduled_request_deduplicates_and_preserves_owner_decision(self):
        files = {path:'b'*64 for path in t.FILES}
        old = {'sha':'a'*40, 'ci_run_id':1, 'run_id':2, 'files':files}
        for entries, current, previous_status in (
            ([old], {}, 'completed'),
            ([], {'sha':'c'*40, 'files':files}, 'completed'),
            ([dict(old, files={path:'c'*64 for path in t.FILES})], {}, 'in_progress'),
        ):
            def fetch(path, token):
                if path.endswith('/jobs?per_page=100'):
                    return {'jobs':[]}
                if '/actions/runs/' in path:
                    return {'status':previous_status}
                if '/actions/workflows/' in path:
                    return {'workflow_runs':[]}
                raise AssertionError(path)
            with self.subTest(entries=entries,current=current), \
                 patch.object(t.release,'read_branch',return_value=('parent',entries)), \
                 patch.object(t,'signed_pointer',return_value=current), \
                 patch.object(t.release,'write_branch') as write:
                with self.assertRaises(t.release.NotReady):
                    t.reserve_request('d'*40,3,files,4,'private','public','key',True,fetch)
                write.assert_not_called()

    def test_eligible_request_writes_one_metadata_ledger(self):
        files = {path:'b'*64 for path in t.FILES}
        sha = 'd'*40
        def fetch(path, token):
            if '/actions/workflows/' in path:
                return {'workflow_runs':[]}
            if '/git/ref/heads/' in path:
                return {'object':{'sha':sha}}
            raise AssertionError(path)
        with patch.object(t.release,'read_branch',return_value=(None,None)), \
             patch.object(t,'signed_pointer',return_value={}), \
             patch.object(t.release,'write_branch') as write:
            t.reserve_request(sha,3,files,4,'private','public','key',True,fetch)
            write.assert_called_once_with(t.REQUEST_REF,'requests.json',
                t.release.canonical([{'sha':sha,'ci_run_id':3,'run_id':4,'files':files}]),None)
