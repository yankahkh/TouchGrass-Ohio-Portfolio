import json, unittest
from collections import defaultdict
from pathlib import Path
from advanced import recommend,compare,plan,similarity,length,available,tokens

def dataset():
    data=json.loads((Path(__file__).resolve().parent.parent/'database/odnr_trails_complete.json').read_text())['features']
    groups=defaultdict(list)
    for f in data:
        a=f['attributes']; name=str(a.get('TRAIL_NAME') or '').strip(); park=str(a.get('LANDS_NAME') or '').strip()
        if name: groups[(name,park)].append(a)
    rows=[]
    for i,((name,park),g) in enumerate(groups.items(),1):
        lengths={round(float(a['Total_Length']),6) for a in g if a.get('Total_Length') not in (None,'')}
        r=dict(trail_id=i,trail_name=name,park_name=park,length_miles=next(iter(lengths)) if len(lengths)==1 else None)
        for key,source in [('activities','USE_CODE'),('difficulty','DIFF_LEVEL'),('accessibility','ACCESS'),('status','STATUS')]: r[key]=', '.join(sorted({str(a[source]) for a in g if a.get(source)}))
        rows.append(r)
    return rows

class Tests(unittest.TestCase):
    def setUp(self): self.rows=dataset()
    def test_recommend(self):
        r=recommend(self.rows,'Hike','Easiest',3); self.assertTrue(r); self.assertEqual(r,sorted(r,key=lambda t:(-t['score'],t['trail_id']))); self.assertTrue(all('hike' in tokens(t['activities']) and available(t) and 0<=t['score']<=100 for t in r)); print('Recommendation:',r[0])
    def test_compare(self):
        a,b=[t for t in self.rows if length(t)][:2]; r=compare(self.rows,[a['trail_id'],b['trail_id']]); self.assertEqual(len(r['selected']),2); self.assertTrue(all(t['trail_id'] not in {a['trail_id'],b['trail_id']} for t in r['similar'])); self.assertEqual(similarity(a,b),similarity(b,a)); print('Similarity:',r['similar'][0])
    def test_plan(self):
        r=plan(self.rows,'Hike',120,2.5,15); self.assertTrue(r); self.assertTrue(all(t['estimated_minutes']<=120 and t['remaining_minutes']>=0 and available(t) for t in r)); print('Planner:',r[0])
    def test_missing_closed(self):
        r=[dict(trail_id=1,length_miles=None),dict(trail_id=2,length_miles=3,status='Open, Closed',activities='Hike')]; self.assertEqual(recommend(r),[]); self.assertEqual(plan(r,'Hike',120,2.5),[])
    def test_accessibility(self):
        r=[dict(trail_id=1,length_miles=3,accessibility='Accessible, Not Evaluated'),dict(trail_id=2,length_miles=3,accessibility='Accessible')]; self.assertEqual([t['trail_id'] for t in recommend(r,accessible=True)],[2])
if __name__=='__main__':
    print('Source-derived trail groups:',len(dataset())); unittest.main()
