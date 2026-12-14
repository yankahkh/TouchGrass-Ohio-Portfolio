"""Deterministic ranking using aggregated trail records from the existing SQL API."""
import math

def tokens(value):
    return {s.strip().casefold() for s in str(value or '').split(',') if s.strip()}

def length(t):
    try:
        n = float(t['length_miles'])
        return n if math.isfinite(n) and n > 0 else None
    except (KeyError, TypeError, ValueError):
        return None

def available(t):
    return not (tokens(t.get('status')) & {'closed', 'planned'})

def recommend(rows, activity='', difficulty='', miles=3, accessible=False):
    results = []
    for t in rows:
        n = length(t)
        if n is None or not available(t): continue
        if activity and activity.casefold() not in tokens(t.get('activities')): continue
        if accessible and tokens(t.get('accessibility')) != {'accessible'}: continue
        distance = max(0, 1-abs(n-miles)/miles)
        d = tokens(t.get('difficulty'))
        match = int(d == {difficulty.casefold()}) if difficulty else 1
        score = 100*(.65*distance+.35*match)
        results.append(dict(t, score=round(score, 2), reason=f'Length fit {distance:.0%}; difficulty fit {match:.0%}'))
    return sorted(results,key=lambda t:(-t['score'],t['trail_id']))[:20]

def similarity(a,b):
    def jac(x,y):
        return len(x&y)/len(x|y) if x and y else 0
    x,y=length(a),length(b)
    l=1-abs(x-y)/max(x,y) if x and y else 0
    d=lambda t: tokens(t.get('difficulty'))-{'notevaluated','not evaluated','varies','unknown'}
    return round(100*(.5*l+.35*jac(tokens(a.get('activities'))-{'unknown','not specified'},tokens(b.get('activities'))-{'unknown','not specified'})+.15*jac(d(a),d(b))),2)

def compare(rows, ids):
    selected=[next((t for t in rows if t['trail_id']==i),None) for i in ids]
    if any(t is None for t in selected): raise ValueError('Trail not found')
    alternatives=[dict(t,score=similarity(selected[0],t)) for t in rows if t['trail_id'] not in ids and available(t)]
    return {'selected':selected,'similar':sorted(alternatives,key=lambda t:(-t['score'],t['trail_id']))[:10]}

def plan(rows, activity, minutes, speed, buffer=15):
    out=[]
    for t in rows:
        n=length(t)
        if n is None or not available(t) or activity.casefold() not in tokens(t.get('activities')): continue
        duration=math.ceil(60*n/speed)+buffer
        if duration<=minutes: out.append(dict(t,estimated_minutes=duration,remaining_minutes=minutes-duration))
    return sorted(out,key=lambda t:(t['remaining_minutes'],t['trail_id']))[:20]
