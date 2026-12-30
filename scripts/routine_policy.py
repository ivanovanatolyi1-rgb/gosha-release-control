"""Conservative, opt-in application-release policy. No private source is logged."""
import ast
import base64
import hashlib
import io
import os
import re
import tokenize

SHA = re.compile(r'[0-9a-f]{40}\Z')
OWNER = 'ivanovanatolyi1-rgb'
OWNER_ID = 345363067
PRIVATE = 'ivanovanatolyi1-rgb/moysklad-analytics'
PRIVATE_ID = 1433526963
BRANCH = 'feature/gosha-telegram'
REVIEW = 'routine-release-review'
GOSHA_FILES = frozenset((
    'gosha/forecast.py', 'gosha/insights.py', 'gosha/procurement_priority.py',
    'gosha/warehouse_analytics.py', 'gosha/local_analytics.py',
    'tests/test_procurement_priority.py', 'tests/test_procurement_evidence.py',
    'tests/test_warehouse_analytics.py', 'tests/test_local_analytics.py',
))
TIM_FILES = frozenset(('gosha/tim.py',))
DISPLAY_METHODS = frozenset(('status', 'connection_status'))


class Ineligible(ValueError):
    """Candidate requires human review; messages must not contain private data."""


def require_schedule(env):
    if (env.get('GITHUB_EVENT_NAME') != 'schedule'
            or env.get('GITHUB_REF') != 'refs/heads/main'
            or env.get('GITHUB_REF_PROTECTED') != 'true'
            or env.get('GITHUB_ACTOR_ID') != str(OWNER_ID)
            or env.get('GITHUB_ACTOR') != OWNER
            or env.get('GITHUB_TRIGGERING_ACTOR') != OWNER
            or env.get('GITHUB_RUN_ATTEMPT') != '1'):
        raise Ineligible('Routine publication requires an original owner schedule on protected main')


def valid_sha(value):
    return isinstance(value, str) and SHA.fullmatch(value) is not None


def verify_merge_chain(previous, sha, token, fetch):
    """Every first-parent transition must be a real PR merged by the owner."""
    current = sha
    for _ in range(25):
        if current == previous:
            return
        commit = fetch(f'repos/{PRIVATE}/commits/{current}', token)
        parents = commit.get('parents', [])
        if commit.get('sha') != current or len(parents) != 2 or not all(
                isinstance(p, dict) and valid_sha(p.get('sha')) for p in parents):
            raise Ineligible('Non-merge transition in the release range')
        summaries = fetch(f'repos/{PRIVATE}/commits/{current}/pulls?per_page=100', token)
        if not isinstance(summaries, list) or not summaries or len(summaries) >= 100:
            raise Ineligible('PR provenance unavailable or incomplete')
        for summary in summaries:
            pr = fetch(f'repos/{PRIVATE}/pulls/{int(summary["number"])}', token)
            if (pr.get('merged') is True and pr.get('merge_commit_sha') == current
                    and pr.get('base', {}).get('ref') == BRANCH
                    and (pr.get('base', {}).get('repo') or {}).get('id') == PRIVATE_ID
                    and (pr.get('merged_by') or {}).get('id') == OWNER_ID):
                break
        else:
            raise Ineligible('Untrusted merge in the release range')
        current = parents[0]['sha']
    if current != previous:
        raise Ineligible('Release range exceeds the routine limit')


def changed_paths(previous, sha, token, fetch):
    if not valid_sha(previous) or not valid_sha(sha) or previous == sha:
        raise Ineligible('A distinct signed baseline is required')
    result = fetch(f'repos/{PRIVATE}/compare/{previous}...{sha}?per_page=100', token)
    files, commits = result.get('files'), result.get('commits')
    count = result.get('total_commits')
    if (result.get('status') != 'ahead'
            or (result.get('merge_base_commit') or {}).get('sha') != previous
            or type(count) is not int or not 0 < count <= 100
            or not isinstance(commits, list) or len(commits) != count
            or not isinstance(files, list) or not 0 < len(files) < 300):
        raise Ineligible('Incomplete, divergent or oversized comparison')
    paths = set()
    for item in files:
        name = item.get('filename')
        if (not isinstance(name, str) or name in paths or item.get('status') != 'modified'
                or item.get('previous_filename')):
            raise Ineligible('Routine releases cannot add, remove or rename files')
        paths.add(name)
    return paths


def source(path, sha, token, fetch):
    item = fetch(f'repos/{PRIVATE}/contents/{path}?ref={sha}', token)
    if item.get('path') != path or item.get('type') != 'file' or item.get('encoding') != 'base64':
        raise Ineligible('Source identity is not confirmed')
    data = base64.b64decode(''.join(item['content'].split()), validate=True)
    if (not 0 < len(data) <= 150000 or item.get('size') != len(data)
            or item.get('sha') != hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest()):
        raise Ineligible('Source blob identity or size differs')
    encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    if encoding != 'utf-8':
        raise Ineligible('Routine source must use UTF-8')
    return data.decode('utf-8')


def display_shape(text):
    """Only Russian display literals in two existing methods may differ."""
    tree = ast.parse(text)
    for top in tree.body:
        if not isinstance(top, ast.ClassDef) or top.name != 'Tim':
            continue
        for method in top.body:
            if not isinstance(method, ast.FunctionDef) or method.name not in DISPLAY_METHODS:
                continue
            for statement in method.body:
                for node in ast.walk(statement):
                    if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                            and re.search(r'[А-Яа-яЁё]', node.value)
                            and not re.search(r'[\x00-\x08\x0b-\x1f]', node.value)):
                        node.value = '[display text]'
    return ast.dump(tree, include_attributes=False)


def eligible(project, previous, sha, token, fetch):
    paths = changed_paths(previous, sha, token, fetch)
    if project == 'gosha':
        if not paths <= GOSHA_FILES or not any(p.startswith('gosha/') for p in paths):
            raise Ineligible('Changes outside the routine read-only module allowlist')
    elif project == 'tim':
        if not paths <= TIM_FILES or 'gosha/tim.py' not in paths:
            raise Ineligible('Changes outside the routine Tim display allowlist')
        if display_shape(source('gosha/tim.py', previous, token, fetch)) != display_shape(
                source('gosha/tim.py', sha, token, fetch)):
            raise Ineligible('Tim executable logic changed; owner review required')
    else:
        raise Ineligible('Unknown project')
    verify_merge_chain(previous, sha, token, fetch)
    head = fetch(f'repos/{PRIVATE}/git/ref/heads/{BRANCH}', token)
    if (head.get('object') or {}).get('sha') != sha:
        raise Ineligible('Private development head advanced')


def select(project, enabled, baseline, sha, token, fetch, env=None):
    """Legacy is unchanged by default. Exceptions fall back to verified review."""
    if enabled != '1':
        return 'legacy', ''
    env = os.environ if env is None else env
    if env.get('GITHUB_EVENT_NAME') != 'schedule':
        return 'review', ''
    try:
        require_schedule(env)
        eligible(project, baseline, sha, token, fetch)
    except Ineligible as exc:
        print(f'Routine channel: {exc}; use owner review')
        return 'review', ''
    return 'routine', baseline


def authorize(mode, enabled, baseline, sha, ci, run, entries, current,
              owner_review, env=None):
    """Require proof-bound authorization immediately before any use of a signing key."""
    if mode == 'legacy' and enabled != '1':
        owner_review(None)
    elif mode == 'review' and enabled == '1':
        owner_review(REVIEW)
    elif mode == 'routine' and enabled == '1':
        require_schedule(os.environ if env is None else env)
        if (not valid_sha(baseline) or not valid_sha(sha) or baseline == sha
                or current.get('sha') != baseline or type(ci) is not int or ci <= 0
                or type(run) is not int or run <= 0 or not isinstance(entries, list)
                or not entries or not isinstance(entries[-1], dict)):
            raise ValueError('Routine release evidence is absent or stale')
        evidence = entries[-1]
        if (evidence.get('sha'), evidence.get('ci_run_id'), evidence.get('run_id')) != (sha, ci, run):
            raise ValueError('Routine release reservation differs from tested identity')
    else:
        raise ValueError('Publication mode is not enabled')
