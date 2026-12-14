"""Load ODNR segment attributes after import_parks.py and import_trails_v2.py."""
import json
from pathlib import Path
from db import connect

def main():
    rows=json.loads((Path(__file__).resolve().parent.parent/'database/odnr_trails_complete.json').read_text())['features']
    c=connect()
    try:
        cur=c.cursor(); cur.execute('SELECT t.trail_id,t.trail_name,t.park_id,p.park_code FROM Trails t LEFT JOIN Parks p ON t.park_id=p.park_id')
        norm=lambda x: str(x or '').strip().casefold()
        trails={(norm(n),norm(code)):(i,p) for i,n,p,code in cur.fetchall()}
        count=0; skipped=0
        for f in rows:
            a=f['attributes']; match=trails.get((norm(a.get('TRAIL_NAME')),norm(a.get('LANDS_NAME'))))
            if not match: skipped+=1; continue
            tid,pid=match; activity=str(a.get('USE_CODE') or 'Unknown').strip() or 'Unknown'
            cur.execute('INSERT INTO Activities(activity_name) VALUES (%s) ON DUPLICATE KEY UPDATE activity_id=LAST_INSERT_ID(activity_id)',(activity,)); aid=cur.lastrowid
            cur.execute('INSERT IGNORE INTO TrailActivities(trail_id,activity_id) VALUES (%s,%s)',(tid,aid))
            cur.execute('''INSERT INTO TrailFeatures(feature_type,odnr_objectid,trail_id,park_id,activity_id,feature_name,segment_length,difficulty,accessibility,surface_type,status,division_code) VALUES ('segment',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE trail_id=VALUES(trail_id),park_id=VALUES(park_id),activity_id=VALUES(activity_id),feature_name=VALUES(feature_name),segment_length=VALUES(segment_length),difficulty=VALUES(difficulty),accessibility=VALUES(accessibility),surface_type=VALUES(surface_type),status=VALUES(status),division_code=VALUES(division_code)''',(a['OBJECTID'],tid,pid,aid,a.get('TRAIL_NAME'),a.get('LENGTH'),a.get('DIFF_LEVEL'),a.get('ACCESS'),a.get('SURF_TYPE'),a.get('STATUS'),a.get('DIVISION'))); count+=1
        c.commit(); print(f'Processed {count} segments; skipped {skipped} unmatched segments')
    finally: c.close()
if __name__=='__main__': main()
