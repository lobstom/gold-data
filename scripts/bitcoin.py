#!/usr/bin/env python3
"""Bitcoin monthly average of daily closes (Coinbase BTC-USD via FRED CBBTCUSD).
Keyless CSV. History starts February 2015, the first month with 25+ daily closes. Weekly
points are appended by weekly_overlay from the same FRED series."""
import csv, datetime as dt, io, json, math, urllib.request

SERIES = 'CBBTCUSD'
SOURCE = 'https://fred.stlouisfed.org/graph/fredgraph.csv?id=' + SERIES
PAGE = 'https://fred.stlouisfed.org/series/' + SERIES
FIRST_MONTH = '2014-12'
MIN_DAYS = 25
LABEL = 'Bitcoin (Coinbase BTC-USD)'


def fetch_daily():
    req = urllib.request.Request(SOURCE, headers={'User-Agent': 'Mozilla/5.0 (compatible; gold-data bitcoin refresh)'})
    with urllib.request.urlopen(req, timeout=120) as r:
        text = r.read().decode('utf8', 'ignore')
    out = {}
    for row in list(csv.reader(io.StringIO(text)))[1:]:
        if len(row) < 2 or row[1] in ('', '.'):
            continue
        try:
            day = dt.date.fromisoformat(row[0].strip()); value = float(row[1])
        except ValueError:
            raise ValueError('FRED ' + SERIES + ': malformed row ' + repr(row[:2]) + ' (possible bot-block page)')
        assert math.isfinite(value) and value > 0
        out[day.isoformat()] = value
    assert len(out) > 3000, 'Insufficient Bitcoin daily history'
    assert len({round(v, 2) for v in out.values()}) > 500, 'Bitcoin series looks flat (possible block page)'
    return out


def make_row(doc, daily, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    def monthly_metal(rid):
        row = next(r for r in doc['items'] if r['id'] == rid)
        # A completed-week Friday can fall on the first of a month; keep only monthly averages.
        f = row.get('freq', '')
        cutoff = f.split('weekly since ')[-1] if 'weekly since ' in f else '9999-12-31'
        return {p[0][:7]: p[2] for p in row['points'] if p[0].endswith('-01') and p[0] < cutoff}
    gold = monthly_metal('gold'); silver = monthly_metal('silver')
    groups = {}
    for day, v in sorted(daily.items()):
        month = day[:7]
        if month < FIRST_MONTH or month >= now.strftime('%Y-%m'):
            continue
        groups.setdefault(month, []).append(v)
    r5 = lambda v: float(f'{v:.5g}')
    points = []; counts = {}
    for month, values in sorted(groups.items()):
        if len(values) < MIN_DAYS or month not in gold or month not in silver:
            continue
        g, s = gold[month], silver[month]; u = sum(values) / len(values)
        assert g > 0 and s > 0
        points.append([month + '-01', r5(u / g), r5(u), r5(u / s)]); counts[month] = len(values)
    assert len(points) >= 100, 'Insufficient matched complete-month Bitcoin/metal history'
    last = points[-1]; m = last[0][:7]
    mlast = last
    note = ('Coinbase BTC-USD daily closes (FRED ' + SERIES + '), averaged by completed month, from February 2015 (first complete month with 25+ daily closes). '
            'USD per bitcoin. Gold and silver denominators are the matching monthly model averages. '
            'Weekly points are completed-week averages of the same daily closes; weekly points carry no silver value. '
            'Bitcoin history starts February 2015. Percentile covers that period only. '
            'Latest is a completed-week average, so it lags today\'s price.')
    # Weekly overlay: completed Mon-Fri weeks after the last month, matched to weekly gold points.
    grow = next(r for r in doc['items'] if r['id'] == 'gold')
    gweek = {p[0]: p[2] for p in grow['points'] if p[0] > points[-1][0]}
    wk = {}
    for day, v in sorted(daily.items()):
        d = dt.date.fromisoformat(day)
        if d.weekday() > 4: continue
        wk.setdefault(d + dt.timedelta(days=4 - d.weekday()), []).append(v)
    today = now.astimezone(dt.timezone(dt.timedelta(hours=-8))).date()
    wpts = []
    for f, vals in sorted(wk.items()):
        fi = f.isoformat()
        if f >= today or len(vals) < 3 or fi not in gweek or fi <= points[-1][0]: continue
        u = sum(vals) / len(vals); wpts.append([fi, r5(u / gweek[fi]), r5(u), None])
    if wpts:
        points += wpts; last = points[-1]; m = last[0]
        freq = 'monthly avg; weekly since ' + wpts[0][0]
        gusd = gweek[m]
    else:
        freq = 'monthly avg'; gusd = gold[m]
    return dict(id='bitcoin', label=LABEL, unit='BTC', freq=freq, asof=m, usd=last[2], goldusd=gusd,
                ozau=last[1], ozag=next((p[3] for p in reversed(points) if p[3] is not None), None), points=points,
                source='Coinbase BTC-USD daily via FRED ' + SERIES, source_url=PAGE,
                source_checked_at=now.isoformat(), source_note=note, monthly_daily_counts=counts)


def apply(doc, log=print, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    daily = fetch_daily(); row = make_row(doc, daily, now); row['retrieval_url'] = SOURCE
    doc['items'] = [r for r in doc['items'] if r['id'] != 'bitcoin']
    pos = next((i + 1 for i, r in enumerate(doc['items']) if r['id'] == 'dow'), len(doc['items']))
    doc['items'].insert(pos, row)
    log('Bitcoin: ' + row['asof'] + ', ' + str(len(row['points'])) + ' points from Feb 2015')
    return row


if __name__ == '__main__':
    import sys
    from pathlib import Path
    p = Path(sys.argv[1] if len(sys.argv) > 1 else 'data.json'); d = json.loads(p.read_text()); apply(d)
    p.write_text(json.dumps(d, separators=(',', ':'), allow_nan=False))
