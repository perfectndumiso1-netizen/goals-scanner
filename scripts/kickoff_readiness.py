"""Report standby configuration only. Zero provider/Meta requests; no key output."""
import argparse
import json
import os
from pathlib import Path
from kickoff_api import settings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='config/kickoff-secondary.json')
    args = parser.parse_args(argv)
    cfg = settings(args.config)
    present = bool(os.getenv('KICKOFF_API_KEY', '').strip())
    report = {'provider': 'kickoffapi', 'role': 'secondary',
              'status': ('configured_verification_enabled' if cfg['verification_enabled'] else 'configured_standby') if present else 'missing_secret',
              'credential_present': present, 'authenticated_verification_performed': False,
              'verification_enabled': cfg['verification_enabled'], 'public_use_enabled': False,
              'daily_budget': cfg['daily_request_budget'], 'per_minute_budget': cfg['requests_per_minute'],
              'provider_requests_this_check': 0, 'primary_provider_changed': False,
              'attribution_required': True}
    print(json.dumps(report, sort_keys=True))
    if os.getenv('GITHUB_STEP_SUMMARY'):
        Path(os.environ['GITHUB_STEP_SUMMARY']).open('a', encoding='utf-8').write(
            '## KickoffAPI secondary readiness\n\n'
            f"- Secret available: **{'yes' if present else 'no'}**\n"
            '- Authenticated API test: **not performed**\n'
            '- Provider requests: **0**\n'
            '- Public fallback: **disabled**\n'
            '- Primary provider, posts and schedules: **unchanged**\n\n'
            'Standby only. Data coverage, durable usage checkpoint integration and free-plan '
            'attribution/redistribution permissions must be verified before activation.\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
