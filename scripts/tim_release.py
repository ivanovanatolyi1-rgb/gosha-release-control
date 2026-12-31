"""Publish metadata only for the separate Tim channel."""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import release
import routine_policy

FILES = ('gosha/tim.py','tests/test_tim.py')
REF = 'refs/heads/release/tim'
REQUEST_REF = 'refs/heads/requests/tim'
ENVIRONMENT = 'tim-production'
NAMESPACE = 'tim-release-v1'
DIGEST = re.compile(r'[a-f0-9]{64}')


def verified_candidate(sha, token, fetch=release.api):
    actual, ci = release.discover(token, fetch)
    if sha and actual != sha:
        raise release.NotReady('Requested SHA is not the verified development head')
    sha = actual
    files = {}
    for name in FILES:
        item=fetch(f'repos/{release.PRIVATE}/contents/{name}?ref={sha}',token)
        if item.get('path')!=name or item.get('type')!='file' or item.get('encoding')!='base64':
            raise ValueError('Source file not confirmed')
        data=base64.b64decode(''.join(item['content'].split()), validate=True)
        if not 0<len(data)<=150000:
            raise ValueError('Source file size is outside the release contract')
        files[name]=hashlib.sha256(data).hexdigest()
    if release.branch_head(token, fetch) != sha:
        raise release.NotReady('Private branch advanced during file verification')
    return sha, ci, files


def verified_files(sha, token, fetch=release.api):
    return verified_candidate(sha, token, fetch)[2]


def valid_files(files):
    return isinstance(files, dict) and set(files) == set(FILES) and all(
        isinstance(value, str) and DIGEST.fullmatch(value) for value in files.values())


def signed_pointer(public):
    if not re.fullmatch(r'ssh-ed25519 [A-Za-z0-9+/]+=*', public):
        raise ValueError('Tim release public key is not configured')
    parent, pointer = release.read_branch(REF, 'current.json')
    if pointer is None and parent is None:
        return {}
    manifest = pointer['manifest']
    if (manifest.get('version') != 1 or manifest.get('project') != 'tim'
            or manifest.get('repository_id') != release.PRIVATE_ID
            or manifest.get('repository') != release.PRIVATE
            or not release.SHA.fullmatch(manifest.get('sha', ''))
            or not valid_files(manifest.get('files'))
            or any(type(manifest.get(k)) is not int or manifest[k] <= 0
                   for k in ('run_id', 'sequence'))):
        raise ValueError('Invalid Tim release pointer')
    with tempfile.TemporaryDirectory() as tmp:
        signers, signature = Path(tmp)/'signers', Path(tmp)/'signature'
        signers.write_text(f'tim-owner namespaces="{NAMESPACE}" {public}\n', encoding='ascii')
        signature.write_text(pointer['signature'], encoding='ascii')
        subprocess.run(['ssh-keygen', '-Y', 'verify', '-f', signers, '-I', 'tim-owner',
                        '-n', NAMESPACE, '-s', signature],
                       input=release.canonical(manifest), stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=10)
    return manifest


def reserve_request(sha, ci, files, run, private_token, public_token, public,
                    automatic, fetch=release.api):
    if (not release.SHA.fullmatch(sha) or not valid_files(files)
            or any(type(n) is not int or n <= 0 for n in (ci, run))):
        raise ValueError('Invalid Tim request')
    parent, entries = release.read_branch(REQUEST_REF, 'requests.json')
    entries = [] if entries is None and parent is None else entries
    if not isinstance(entries, list) or any(
        not isinstance(e, dict) or set(e) != {'sha', 'ci_run_id', 'run_id', 'files'}
        or not isinstance(e['sha'], str) or not release.SHA.fullmatch(e['sha'])
        or not valid_files(e['files'])
        or any(type(e[k]) is not int or e[k] <= 0 for k in ('ci_run_id', 'run_id'))
        for e in entries):
        raise ValueError('Invalid Tim request ledger')
    if any(entry['sha'] == sha for entry in entries):
        raise release.NotReady('This SHA was already requested')
    current = signed_pointer(public)
    if current.get('files') == files:
        raise release.NotReady('No change to the published Tim files')
    if entries:
        previous = entries[-1]
        prefix = f'repos/{release.PUBLIC}/actions/runs/{previous["run_id"]}'
        if fetch(prefix, public_token).get('status') != 'completed':
            raise release.NotReady('Previous Tim request is still pending')
        jobs = fetch(prefix + '/jobs?per_page=100', public_token)['jobs']
        for job in jobs:
            for step in job.get('steps', []):
                if (step.get('name') == 'Verify the owner approval and sign only the tested metadata'
                    and step.get('started_at') and step.get('conclusion') not in ('success', 'skipped')
                    and current.get('run_id') != previous['run_id']):
                    raise release.NotReady('Previous Tim publication result is unresolved')
        if automatic and previous['files'] == files:
            raise release.NotReady('Same Tim files as previous request; owner decision preserved')
    for status in ('waiting', 'pending'):
        runs = fetch(f'repos/{release.PUBLIC}/actions/workflows/tim-release.yml/runs?status={status}&per_page=100',
                     public_token)['workflow_runs']
        if any(item['id'] != run for item in runs):
            raise release.NotReady('Another Tim release is waiting')
    release.verify_forward(current.get('sha'), sha, private_token, fetch)
    if release.branch_head(private_token, fetch) != sha:
        raise release.NotReady('Private branch advanced before reservation')
    data = release.canonical([*entries, {'sha': sha, 'ci_run_id': ci, 'run_id': run, 'files': files}])
    # Metadata only; a non-fast-forward racer cannot obtain a second approval request.
    release.write_branch(REQUEST_REF, 'requests.json', data, parent)


def verify_owner(run_id, token, fetch=release.api, *, environment=ENVIRONMENT):
    reviews=fetch(f'repos/{release.PUBLIC}/actions/runs/{run_id}/approvals',token)
    decisions=[r.get('state') for r in reviews if (r.get('user') or {}).get('id')==release.OWNER_ID
               and any(e.get('name')==environment for e in r.get('environments',[]))]
    if not decisions or any(item!='approved' for item in decisions):
        raise ValueError('No verified owner approval in the required environment')


def sign(sha,run_id,sequence,files,pem,public):
    if (not release.SHA.fullmatch(sha) or not all(0<n<2**63 for n in (run_id,sequence))
            or set(files)!=set(FILES) or any(not DIGEST.fullmatch(v) for v in files.values())
            or not re.fullmatch(r'ssh-ed25519 [A-Za-z0-9+/]+=*',public) or not pem):
        raise ValueError('Invalid metadata or Tim key')
    manifest=dict(version=1,project='tim',repository=release.PRIVATE,repository_id=release.PRIVATE_ID,
                  sha=sha,run_id=run_id,sequence=sequence,files=files)
    with tempfile.TemporaryDirectory() as tmp:
        key=Path(tmp)/'key';key.touch(mode=0o600);key.write_text(pem.rstrip('\n')+'\n')
        message=Path(tmp)/'manifest';message.write_bytes(release.canonical(manifest))
        def ssh(*args):
            return subprocess.run(['ssh-keygen',*args],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL,check=True,timeout=15).stdout
        if b' '.join(ssh('-y','-P','','-f',key).split()[:2]).decode()!=public:
            raise ValueError('The Tim public key differs from the signing key')
        ssh('-Y','sign','-f',key,'-n',NAMESPACE,message)
        signature=message.with_suffix('.sig').read_text(encoding='ascii')
    return release.canonical(dict(manifest=manifest,signature=signature))


def main():
    if sys.argv[1:]==['review-probe']:
        if (os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
                or os.environ.get('GITHUB_REF') != 'refs/heads/main'
                or os.environ.get('GITHUB_REF_PROTECTED') != 'true'
                or os.environ.get('GITHUB_ACTOR_ID') != str(release.OWNER_ID)
                or os.environ.get('GITHUB_ACTOR') != routine_policy.OWNER
                or os.environ.get('GITHUB_TRIGGERING_ACTOR') != routine_policy.OWNER
                or os.environ.get('GITHUB_RUN_ATTEMPT') != '1'):
            raise ValueError('Probe requires original protected-main owner run')
        verify_owner(int(os.environ['GITHUB_RUN_ID']), os.environ['GH_TOKEN'],
                     environment=routine_policy.REVIEW)
        print('Keyless exception-review gate verified; no release was signed or published')
    elif sys.argv[1:]==['verify']:
        automatic = os.environ.get('REQUEST_AUTOMATIC') == 'true'
        requested = os.environ.get('REQUEST_SHA', '')
        if not automatic and not release.SHA.fullmatch(requested):
            raise ValueError('Explicit full SHA required for manual request')
        private_token = os.environ['TIM_PRIVATE_CI_TOKEN']
        try:
            sha, ci, files = verified_candidate(requested, private_token)
            enabled = os.environ.get('ROUTINE_ENABLED', '')
            baseline = signed_pointer(os.environ['TIM_RELEASE_SIGNING_PUBLIC']).get('sha', '') if enabled == '1' else ''
            mode, baseline = routine_policy.select('tim', enabled, baseline, sha, private_token, release.api)
            reserve_request(sha, ci, files, int(os.environ['GITHUB_RUN_ID']), private_token,
                            os.environ['GH_TOKEN'], os.environ['TIM_RELEASE_SIGNING_PUBLIC'], automatic)
        except release.NotReady as exc:
            print(f'No eligible Tim release: {exc}')
            return
        with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as out:
            out.write(f'sha={sha}\nfiles={json.dumps(files,separators=(",",":"))}\nmode={mode}\nbaseline={baseline}\nci={ci}\n')
    elif sys.argv[1:]==['publish']:
        run=int(os.environ['GITHUB_RUN_ID']);seq=int(os.environ['GITHUB_RUN_NUMBER'])
        mode = os.environ.get('RELEASE_MODE', 'legacy')
        token = os.environ['GH_TOKEN']
        public = os.environ['TIM_RELEASE_SIGNING_PUBLIC']
        _, entries = release.read_branch(REQUEST_REF, 'requests.json') if mode == 'routine' else (None, [])
        current = signed_pointer(public) if mode == 'routine' else {}
        if mode == 'routine' and (not entries or entries[-1].get('files') != json.loads(os.environ['CHECKED_FILES'])):
            raise ValueError('Tim reservation file digests differ')
        routine_policy.authorize(
            mode, os.environ.get('ROUTINE_ENABLED', ''), os.environ.get('BASELINE_SHA', ''),
            os.environ['CHECKED_SHA'], int(os.environ.get('PRIVATE_CI_RUN', '0')), run,
            entries, current, lambda env: verify_owner(run, token, environment=env or ENVIRONMENT))
        if public in (os.environ.get('GOSHA_SIGNING_PUBLIC'),os.environ.get('CONTROLLER_MIGRATION_PUBLIC')):
            raise ValueError('Tim requires an independent release key')
        prior,pointer=release.read_branch(REF,'current.json')
        if pointer and pointer['manifest']['sequence']>=seq:
            raise ValueError('This sequence is older than or equal to the current Tim release')
        blob=sign(os.environ['CHECKED_SHA'],run,seq,json.loads(os.environ['CHECKED_FILES']),
                  os.environ['TIM_RELEASE_SIGNING_KEY'],public)
        release.write_branch(REF,'current.json',blob,prior)
    else:
        raise ValueError('Unknown Tim release operation')


if __name__=='__main__':
    try:main()
    except Exception as error:
        raise SystemExit('Tim release blocked: '+type(error).__name__) from None
