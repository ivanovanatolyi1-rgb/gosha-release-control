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

FILES = ('gosha/tim.py','tests/test_tim.py')
REF = 'refs/heads/release/tim'
ENVIRONMENT = 'tim-production'
NAMESPACE = 'tim-release-v1'
DIGEST = re.compile(r'[a-f0-9]{64}')


def verified_files(sha, token, fetch=release.api):
    actual, _ = release.discover(token, fetch)
    if actual != sha:
        raise ValueError('Requested SHA is not the verified development head')
    files = {}
    for name in FILES:
        item=fetch(f'repos/{release.PRIVATE}/contents/{name}?ref={sha}',token)
        if item.get('path')!=name or item.get('type')!='file' or item.get('encoding')!='base64':
            raise ValueError('Source file not confirmed')
        data=base64.b64decode(''.join(item['content'].split()), validate=True)
        if not 0<len(data)<=150000:
            raise ValueError('Source file size is outside the release contract')
        files[name]=hashlib.sha256(data).hexdigest()
    return files


def verify_owner(run_id, token, fetch=release.api):
    reviews=fetch(f'repos/{release.PUBLIC}/actions/runs/{run_id}/approvals',token)
    decisions=[r.get('state') for r in reviews if (r.get('user') or {}).get('id')==release.OWNER_ID
               and any(e.get('name')==ENVIRONMENT for e in r.get('environments',[]))]
    if not decisions or any(item!='approved' for item in decisions):
        raise ValueError('No verified owner approval in tim-production')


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
    if sys.argv[1:]==['verify']:
        sha=os.environ['REQUEST_SHA']
        files=verified_files(sha,os.environ['TIM_PRIVATE_CI_TOKEN'])
        with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as out:
            out.write(f'sha={sha}\nfiles={json.dumps(files,separators=(",",":"))}\n')
    elif sys.argv[1:]==['publish']:
        run=int(os.environ['GITHUB_RUN_ID']);seq=int(os.environ['GITHUB_RUN_NUMBER'])
        verify_owner(run,os.environ['GH_TOKEN'])
        public=os.environ['TIM_RELEASE_SIGNING_PUBLIC']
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
