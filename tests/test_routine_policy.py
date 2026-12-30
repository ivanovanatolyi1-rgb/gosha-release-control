import base64
import hashlib
import unittest
from unittest.mock import Mock, patch

from scripts import routine_policy as policy

OLD = 'a' * 40
NEW = 'b' * 40
OTHER = 'c' * 40
ENV = dict(GITHUB_EVENT_NAME='schedule', GITHUB_REF='refs/heads/main',
           GITHUB_REF_PROTECTED='true', GITHUB_ACTOR_ID=str(policy.OWNER_ID),
           GITHUB_ACTOR=policy.OWNER, GITHUB_TRIGGERING_ACTOR=policy.OWNER,
           GITHUB_RUN_ATTEMPT='1')


def compare(paths, **overrides):
    return dict(status='ahead', merge_base_commit={'sha': OLD}, total_commits=1,
                commits=[{'sha': NEW}], files=[dict(filename=p, status='modified') for p in paths],
                **overrides) if not overrides else {
                    **compare(paths), **overrides}


def blob(text):
    data = text.encode()
    return dict(path='gosha/tim.py', type='file', encoding='base64', size=len(data),
                sha=hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest(),
                content=base64.b64encode(data).decode())


def chain():
    return [
        dict(sha=NEW, parents=[{'sha': OLD}, {'sha': OTHER}]),
        [{'number': 1}],
        dict(merged=True, merge_commit_sha=NEW, base=dict(ref=policy.BRANCH, repo={'id': policy.PRIVATE_ID}),
             merged_by={'id': policy.OWNER_ID}),
        {'object': {'sha': NEW}},
    ]


class RoutineTests(unittest.TestCase):
    def test_default_and_manual_always_require_review(self):
        fetch = Mock()
        self.assertEqual(policy.select('tim', '', OLD, NEW, 'fixture', fetch, ENV), ('legacy', ''))
        self.assertEqual(policy.select('tim', '1', OLD, NEW, 'fixture', fetch,
                                       {**ENV, 'GITHUB_EVENT_NAME':'workflow_dispatch'}), ('review', ''))
        fetch.assert_not_called()

    def test_schedule_checks_every_trust_field(self):
        policy.require_schedule(ENV)
        for key in ENV:
            with self.subTest(key=key), self.assertRaises(policy.Ineligible):
                policy.require_schedule({**ENV, key:'wrong'})

    def test_gosha_shadow_eligible_and_sensitive_paths_blocked(self):
        allowed = compare(['gosha/forecast.py', 'tests/test_local_analytics.py'])
        self.assertEqual(policy.select('gosha', '1', OLD, NEW, 'fixture',
                                      Mock(side_effect=[allowed, *chain()]), ENV), ('routine', OLD))
        for path in ('gosha/dispatch.py', 'gosha/bot.py', 'gosha/clients.py', 'deploy/pull/updater.py',
                     '.github/workflows/gosha.yml', 'gosha/tim.py', 'requirements.txt'):
            with self.subTest(path=path), self.assertRaises(policy.Ineligible):
                policy.eligible('gosha', OLD, NEW, 'fixture',
                                Mock(return_value=compare(['gosha/forecast.py', path])))

    def test_incomplete_compare_and_untrusted_merge_rejected(self):
        paths = ['gosha/forecast.py']
        for bad in (compare(paths, status='diverged'), compare(paths, total_commits=2),
                    compare(paths, files=[dict(filename=paths[0], status='renamed')]),
                    compare(paths, files=[dict(filename=paths[0], status='modified')]*300)):
            with self.subTest(bad=bad['status']), self.assertRaises(policy.Ineligible):
                policy.eligible('gosha', OLD, NEW, 'fixture', Mock(return_value=bad))
        for i, bad in ((0,dict(sha=NEW,parents=[{'sha':OLD}])), (1, []),
                       (2,{**chain()[2], 'merged_by':{'id':9}}), (3,{'object':{'sha':OTHER}})):
            evidence=chain(); evidence[i]=bad
            with self.subTest(index=i), self.assertRaises(policy.Ineligible):
                policy.eligible('gosha', OLD, NEW, 'fixture',
                                Mock(side_effect=[compare(paths),*evidence]))

    def test_tim_display_only_and_blob_integrity(self):
        old = 'class Tim:\n    def status(self):\n        return "Статус"\n'
        new = old.replace('Статус', 'Готово')
        args = ('tim', OLD, NEW, 'fixture')
        files = compare(['gosha/tim.py'])
        policy.eligible(*args, Mock(side_effect=[files, blob(old),blob(new),*chain()]))
        for changed in (new.replace('return ', 'return self.secret + '),
                        new.replace('status', 'access'),
                        new+'\nimport os\n'):
            with self.assertRaises(policy.Ineligible):
                policy.eligible(*args, Mock(side_effect=[files,blob(old),blob(changed)]))
        with self.assertRaises(policy.Ineligible):
            policy.eligible(*args, Mock(side_effect=[files,blob(old),{**blob(new),'sha':OTHER}]))
        with self.assertRaises(policy.Ineligible):
            policy.eligible(*args, Mock(return_value=compare(['gosha/tim.py','tests/test_tim.py'])))

    def test_authorize_flag_approval_and_exact_reservation(self):
        review=Mock()
        entries=[{'sha':NEW,'ci_run_id':10,'run_id':20}]
        current={'sha':OLD}
        def authorize(mode='routine', enabled='1', baseline=OLD, sha=NEW, ci=10, run=20,
                      ledger=entries, pointer=current, env=ENV):
            return policy.authorize(mode,enabled,baseline,sha,ci,run,ledger,pointer,review,env)
        authorize('legacy','')
        review.assert_called_once_with(None); review.reset_mock()
        authorize('review','1')
        review.assert_called_once_with(policy.REVIEW); review.reset_mock()
        authorize()
        review.assert_not_called()
        for bad in ({'enabled':''}, {'baseline':OTHER}, {'sha':OTHER}, {'ci':11}, {'run':21},
                    {'ledger':[]}, {'pointer':{'sha':OTHER}}, {'mode':'legacy'},
                    {'env':{**ENV,'GITHUB_RUN_ATTEMPT':'2'}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                authorize(**bad)
        review.assert_not_called()

    def test_tim_publish_stops_before_signing_if_activation_or_evidence_is_invalid(self):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
        import tim_release as tim
        files={path:'d'*64 for path in tim.FILES}
        import json
        env={**ENV,'GITHUB_RUN_ID':'20','GITHUB_RUN_NUMBER':'30','GH_TOKEN':'fixture',
             'TIM_RELEASE_SIGNING_PUBLIC':'fixture','CHECKED_SHA':NEW,
             'CHECKED_FILES':json.dumps(files),'RELEASE_MODE':'routine',
             'ROUTINE_ENABLED':'1','BASELINE_SHA':OLD,'PRIVATE_CI_RUN':'10'}
        with patch.object(tim.release,'read_branch',return_value=('p',[{
                'sha':NEW,'ci_run_id':10,'run_id':20,'files':files}])), \
             patch.object(tim,'signed_pointer',return_value={'sha':OTHER}), \
             patch.object(tim,'sign') as sign, patch('sys.argv',['tim_release','publish']), \
             patch.dict(tim.os.environ,env,clear=True):
            with self.assertRaises(ValueError):
                tim.main()
            sign.assert_not_called()
