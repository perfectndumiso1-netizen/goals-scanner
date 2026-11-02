"""Two-call private verification. Artifact host acknowledges every checkpoint over stdin.

No factual payloads, account identifiers, keys, raw exceptions or signed URLs are
reported. Only this main-only serialized workflow may own this provider ledger.
"""
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.request import Request, build_opener
import zipfile

import kickoff_api as ko
from scripts.inspect_facebook_recovery import github_download

WORKFLOW = 'kickoff-secondary-test.yml'
BOOTSTRAP_BRANCH = 'arena/94e9594d-goals-scanner'
MAX_STATE_BYTES = 64 * 1024


class ProbeBlocked(RuntimeError):
    pass


def identity(env):
    repo = env.get('GITHUB_REPOSITORY', '')
    allowed_ref = env.get('GITHUB_REF') == 'refs/heads/main'
    if env.get('GITHUB_EVENT_NAME') == 'pull_request':
        try:
            event = json.loads(Path(env['GITHUB_EVENT_PATH']).read_text())
            pr = event['pull_request']
            allowed_ref = (pr['head']['ref'] == BOOTSTRAP_BRANCH and pr['base']['ref'] == 'main' and
                str(pr['head']['repo']['id']) == env.get('GITHUB_REPOSITORY_ID') and
                env.get('GITHUB_REF') == f"refs/pull/{event['number']}/merge")
        except Exception:
            allowed_ref = False
    if (not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo) or
        not allowed_ref or
        any(not re.fullmatch(r'[1-9][0-9]*', env.get(k, '')) for k in
            ('GITHUB_REPOSITORY_ID', 'GITHUB_RUN_ID', 'GITHUB_RUN_NUMBER', 'GITHUB_RUN_ATTEMPT'))):
        raise ProbeBlocked('main_only_identity_required')
    return 'kickoff-free-v1-' + env['GITHUB_REPOSITORY_ID'] + '-'


def github_json(repo, endpoint, token):
    try:
        request = Request(f'https://api.github.com/repos/{repo}/{endpoint}', headers={
            'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json'})
        with build_opener(ko._NoRedirect()).open(request, timeout=30) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError()
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError()
        return data
    except Exception:
        raise ProbeBlocked('github_state_read_failed') from None


def restore(env, api=github_json, download=github_download):
    prefix = identity(env)
    repo, token = env['GITHUB_REPOSITORY'], env.get('GH_READ_TOKEN', '')
    if not token:
        raise ProbeBlocked('github_read_token_missing')
    current, attempt = int(env['GITHUB_RUN_ID']), int(env['GITHUB_RUN_ATTEMPT'])
    number = int(env['GITHUB_RUN_NUMBER'])
    if number == 1 and attempt == 1:
        # This is a brand-new workflow and namespace, not a missing-ledger reset.
        state = ko.initial_state(datetime.now(timezone.utc))
        state.update(schema=1, namespace=prefix)
        return state
    if attempt > 1:
        previous, previous_attempt = current, attempt - 1
    else:
        candidates = []
        for page in range(1, 21):
            data = api(repo, f'actions/workflows/{WORKFLOW}/runs?per_page=100&page={page}', token)
            rows = data['workflow_runs']
            candidates.extend(r for r in rows if r['run_number'] < number and r['head_branch'] in ('main', BOOTSTRAP_BRANCH) and
                str(r['head_repository']['id']) == env['GITHUB_REPOSITORY_ID'])
            if candidates or len(rows) < 100:
                break
        if not candidates:
            raise ProbeBlocked('prior_run_missing_no_bootstrap')
        prior = max(candidates, key=lambda r: r['run_number'])
        if prior['status'] != 'completed' or str(prior['head_repository']['id']) != env['GITHUB_REPOSITORY_ID']:
            raise ProbeBlocked('prior_run_not_final')
        previous, previous_attempt = prior['id'], prior['run_attempt']
    # Require the PRIOR RUN'S FINAL receipt, not an older available artifact.
    # Missing/expired/cancelled/ambiguous runs cannot silently reset the ledger.
    expected = f'{prefix}{previous}-{previous_attempt}-final'
    data = api(repo, f'actions/runs/{previous}/artifacts?per_page=100', token)
    if type(data['total_count']) is not int or data['total_count'] > 100:
        raise ProbeBlocked('artifact_index_incomplete')
    matches = [a for a in data['artifacts'] if a['name'] == expected]
    if len(matches) != 1 or matches[0]['expired'] or type(matches[0]['id']) is not int:
        raise ProbeBlocked('final_checkpoint_missing_or_expired')
    directory = Path('tmp/kickoff-probe/restore'); directory.mkdir(parents=True, exist_ok=True)
    archive = directory / 'state.zip'
    download(repo, f"actions/artifacts/{matches[0]['id']}/zip", archive, token)
    with zipfile.ZipFile(archive) as source:
        files = source.infolist()
        if len(files) != 1 or files[0].filename != 'state.json' or files[0].file_size > MAX_STATE_BYTES:
            raise ProbeBlocked('invalid_checkpoint_archive')
        state = json.loads(source.read(files[0]))
    archive.unlink()
    if (state.get('schema') != 1 or state.get('namespace') != prefix or
        state.get('last_run_id') != str(previous) or state.get('last_run_attempt') != str(previous_attempt)):
        raise ProbeBlocked('checkpoint_identity_mismatch')
    return state


class Bridge:
    def __init__(self, env, output=None, input_stream=None):
        self.env, self.output, self.input = env, output or sys.stdout, input_stream or sys.stdin
        self.sequence = 0

    def checkpoint(self, state):
        self.sequence += 1
        value = deepcopy(state)
        # No reference dataset is retained in public-repository artifacts.
        value['kickoff_api']['cache'] = {}
        value.update(last_run_id=self.env['GITHUB_RUN_ID'], last_run_attempt=self.env['GITHUB_RUN_ATTEMPT'])
        if len(json.dumps(value).encode()) > MAX_STATE_BYTES:
            return False
        print(json.dumps({'event': 'checkpoint', 'sequence': self.sequence, 'state': value}),
              file=self.output, flush=True)
        return self.input.readline().strip() == f'ACK:{self.sequence}'


class CountingOpener:
    def __init__(self, report):
        self.report = report
        self.inner = build_opener(ko._NoRedirect())

    def open(self, request, timeout):
        self.report['provider_requests'] += 1
        try:
            response = self.inner.open(request, timeout=timeout)
            self.report['last_http_status'] = response.status
            return response
        except HTTPError as error:
            self.report['last_http_status'] = error.code
            raise


def run(env=None, loader=restore, bridge=None, client_class=ko.Client):
    env = os.environ if env is None else env
    report = {'credential_present': bool(env.get('KICKOFF_API_KEY', '').strip()),
              'provider_requests': 0, 'request_ceiling': 2, 'authenticated': False,
              'factual_data_verified': False, 'league_records_received': 0,
              'public_fallback_enabled': False, 'status': 'blocked'}
    bridge = bridge or Bridge(env)
    try:
        identity(env)
        state = loader(env)
        cfg = ko.settings()
        if cfg['verification_enabled'] is not True:
            raise ProbeBlocked('verification_disabled')
        client = client_class(cfg, state, checkpoint=bridge.checkpoint)
        client._budget(datetime.now(timezone.utc))  # Validate restored state before preserving it.
        if not bridge.checkpoint(state):
            raise ProbeBlocked('initial_checkpoint_unacknowledged')
        if not report['credential_present']:
            raise ProbeBlocked('kickoff_secret_missing')
        client.opener = CountingOpener(report)
        client.request('account/status', cached=False)
        report['authenticated'] = True
        payload = client.request('leagues', {'limit': 1}, cached=False)['payload']['data']
        if (not isinstance(payload, list) or len(payload) != 1 or not isinstance(payload[0], dict) or
            not isinstance(payload[0].get('id'), str) or not re.fullmatch(r'lg_[A-Za-z0-9_-]{1,128}', payload[0]['id'])):
            raise ProbeBlocked('league_reference_schema_unverified')
        report.update(status='verified', factual_data_verified=True, league_records_received=1)
    except ProbeBlocked as error:
        report['reason'] = str(error)
    except ko.KickoffError as error:
        report['reason'] = 'provider_guard_rejected'
        if 'client' in locals(): report['rate_observation'] = getattr(client, 'last_rate_observation', {})
        report['guard_diagnostic'] = str(error)  # Client emits fixed diagnostics only.
    except Exception:
        report['reason'] = 'verification_unavailable_details_omitted'
    print(json.dumps({'event': 'result', 'report': report}), file=bridge.output, flush=True)
    return 0 if report['status'] == 'verified' else 1


if __name__ == '__main__':
    raise SystemExit(run())
