"""Bind a scheduled refresh to the intended Pacific week, without backdating capture."""
import datetime as dt
import json
import urllib.request
from zoneinfo import ZoneInfo

TZ = ZoneInfo('America/Los_Angeles')
MONDAY_CRON = '30 12 * * 1'


def monday_for_publish(now, schedule=None, created_at=None):
    if now.utcoffset() is None:
        raise ValueError('A timezone-aware runtime timestamp is required')
    today = now.astimezone(TZ).date()
    if schedule is None and created_at is None:
        if today.weekday() != 0:
            raise ValueError('Manual publishing allowed on Monday only; use manual test for other days')
        return today
    if schedule != MONDAY_CRON or not created_at:
        raise ValueError('Only the named Monday schedule may use the late-run window')
    created = dt.datetime.fromisoformat(created_at.replace('Z', '+00:00'))
    if created.utcoffset() is None or created > now:
        raise ValueError('Missing, future, or timezone-naive scheduled run creation timestamp')
    creation_day = created.astimezone(TZ).date()
    if creation_day.weekday() not in (0, 1):
        raise ValueError('Scheduled refresh creation outside Monday–Tuesday Pacific')
    monday = creation_day - dt.timedelta(days=creation_day.weekday())
    if not monday <= today <= monday + dt.timedelta(days=1):
        raise ValueError('Scheduled refresh executing outside the intended Monday–Tuesday Pacific window')
    return monday


def scheduled_identity(env):
    """Read the public, native run record; do not trust a workflow input or a local clock as identity."""
    if env.get('GITHUB_ACTIONS') != 'true' or env.get('GITHUB_EVENT_NAME') != 'schedule':
        raise ValueError('Scheduled publishing requires a native GitHub schedule event')
    if env.get('REFRESH_CRON') != MONDAY_CRON or not env.get('GITHUB_RUN_ID', '').isdigit():
        raise ValueError('Unexpected schedule expression or run identifier')
    run_id = int(env['GITHUB_RUN_ID'])
    url = f'https://api.github.com/repos/lobstom/gold-data/actions/runs/{run_id}'
    request = urllib.request.Request(url, headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'gold-data-refresh'})
    with urllib.request.urlopen(request, timeout=15) as response:
        run = json.load(response)
    if (run.get('id'), run.get('event'), run.get('path'), run.get('head_branch'), run.get('head_sha')) != (
        run_id, 'schedule', '.github/workflows/refresh.yml', 'main', env.get('GITHUB_SHA')
    ):
        raise ValueError('Native run record does not match the checked-out scheduled refresh')
    return env['REFRESH_CRON'], run['created_at']


def last_completed_friday(today):
    """Most recent completed Friday, never the current partial business week."""
    delta = (today.weekday() - 4) % 7 or 7
    return today - dt.timedelta(days=delta)


def can_freeze(workdir, target):
    """Reject backfill behind a newer frozen vintage; never replace the same date."""
    if target.exists():
        return False
    if any(p.name > target.name for p in workdir.glob('????-??-??.json')):
        raise ValueError('Refusing to move the current manifest behind a newer frozen vintage')
    return True
