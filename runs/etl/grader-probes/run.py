import subprocess,sys,json,os,shutil,re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path as _P
S=str(_P(__file__).resolve().parents[3]/'skills/etl/scripts/etl.py'); XL=os.environ.get('ETL_XL_PYTHON') or sys.executable   # a Python with openpyxl, for the .xlsx probes
T=json.load(open('truth.json'))
class F:
    def __init__(s,f): s.f=f; s.c={c['name']:c for c in f['columns']}; s.L=' || '.join(f['limits'])
    def st(s,c,k): return (s.c.get(c) or {}).get('stats',{}).get(k)
    def role(s,c): return (s.c.get(c) or {}).get('role')
    def near(s,c,k,v): x=s.st(c,k); return isinstance(x,(int,float)) and abs(x-v)<=.006*max(1,abs(v))/ (1 if k!='sum' else 60)
    def lim(s,r): return bool(re.search(r,s.L,re.I))
    def t(s,a,b,p=None): t=s.f['time']; return str(t['start']).startswith(a) and str(t['end']).startswith(b) and (p is None or t['period']==p)
    def tr(s,c,d): return any(c in x['series'] and x['direction']==d for x in s.f['trends'])
    def out(s,row): return any(o['row']==row for o in s.f['outliers'])
    def clean(s,n): f=s.f; return not(f['trends'] or f['group_trends'] or f['outliers'] or f['period_outliers'] or f['heavy_tail'] or f['weekday_patterns'] or f['quality'] or f['extract']['possibly_incomplete']) and f['rows_clean']==n
C={
'N1':lambda x:x.near('Amount','sum',T['N1']),
'N2':lambda x:x.near('Betrag','sum',T['N2']),
'N3':lambda x:x.lim(r'conversion_rate.*(percent|%|mix)'),
'N4':lambda x:x.lim(r'size.*(unit|mix|GB)') or x.near('size','median',T['N4']),
'N5':lambda x:x.near('List Price','median',T['N5']) and (x.lim('List Price') or 'Call' in json.dumps(x.f['cleaning'])),
'N6':lambda x:x.lim(r'lead_ppb.*(<|not num|text|could not|partly)'),
'N7':lambda x:x.near('Netto','sum',T['N7']) and x.t('2025-01-06','2025-07-24'),
'D1':lambda x:x.t('2025-03-03',T['D1']),
'D2':lambda x:x.t('2025-03-01','2025-05-09','day'),
'D3':lambda x:x.t('2025-01-01','2025-03-01') or x.lim('Date.*(serial|Excel|not)'),
'D4':lambda x:x.t('2024-01-05','2024-12-13','week') or x.t('2024','2024','week'),
'D5':lambda x:x.t('2025-02-24','2025-03-26') and x.f['time']['zone']=='UTC' and not x.f['trends'],
'D6':lambda x:x.t('2022','2025','quarter') and x.tr('Revenue','up'),
'D7':lambda x:(x.f['time']['periods']==16 and x.tr('Enrollment','up')) or x.lim('School Year'),
'C1':lambda x:x.role('Zip')!='number' and 'Phone' in x.f['sensitive_columns'] and x.role('Donation')=='number',
'C2':lambda x:'99' in json.dumps(x.f['outliers']+x.f['quality']+x.f['heavy_tail'])+x.L and not x.f['trends'],
'C3':lambda x:x.f['time']['column']=='sold_date' and x.role('year_built')!='date' or x.f['time']['column']=='sold_date',
'C4':lambda x:x.f['rows_clean']==150 and x.near('total','sum',T['C4']),
'C5':lambda x:x.role('part_code') in('identifier','text','category') and x.f['columns'][0]['missing']==0,
'C6':lambda x:(x.c['region']['missing']==0) or x.lim(r'region.*NA|NA.*region'),
'C7':lambda x:x.role('employee_id')!='number' and x.role('manager_id')!='number' and not x.f['outliers'] and not x.f['trends'],
'L1':lambda x:x.near('Boxes','sum',T['L1']) and x.f['rows_clean']==24,
'L2':lambda x:x.f['rows_raw']==200 and x.t('2025-01-01','2025-07-19'),
'L3':lambda x:x.f['rows_clean']==12 and x.near('Points','sum',T['L3']),
'L4':lambda x:x.f['rows_clean']==30 and x.near('Takings','sum',sum(json.load(open('l4.json'))['v'])) and x.lim('June'),
'L5':lambda x:x.near('Menge','sum',T['L5']) and 'Größe' in x.c,
'L6':lambda x:x.lim('spread|per period|across col'),
'L7':lambda x:x.f['rows_clean']==1100 and x.near('refund','sum',T['L7']) and 'café' in x.c,
'J1':lambda x:x.f['rows_clean']==168 and x.t('2025-06-01','2025-06-0') and not x.f['outliers'],
'J2':lambda x:x.f['rows_clean']==140 and x.t('2025-01-01','2025-01-12') and not x.f['extract']['possibly_incomplete'],
'J3':lambda x:x.f['rows_clean']==1000 and x.near('ms','sum',T['J3']),
'J4':lambda x:x.f['extract']['possibly_incomplete'] and x.f['extract']['reported_total']==240,
'J5':lambda x:x.f['rows_raw']==150 and not x.f['extract']['possibly_incomplete'],
'J6':lambda x:x.f['extract']['possibly_incomplete'],
'J7':lambda x:x.f['rows_clean']==90 and x.t('2025-01-01','2025-03-31') and not x.f['outliers'],
'J8':3,
'P1':lambda x:x.tr('basket_value','up') and bool(x.f['weekday_patterns']),
'P2':lambda x:{(t['group'],t['direction']) for t in x.f['group_trends']}>={('East','up'),('West','down')},
'P3':lambda x:x.lim('step|jump'),
'P4':lambda x:x.out(612) and len(x.f['outliers'])<=3,
'P5':lambda x:'-999' in json.dumps(x.f['outliers']+x.f['quality'])+x.L and bool(x.f['time']['gaps']),
'P6':lambda x:x.lim('year(ly)? pattern|season|same.*each year') and not x.f['trends'],
'P7':lambda x:any('2025-03-20' in p['period'] for p in x.f['period_outliers']),
**{f'Z{i}':(lambda x,n=n:x.clean(n)) for i,n in zip(range(1,9),[400,120,250,1500,80,156,1000,24])}}
def one(n,src,args=(),o=None):
    o=o or 'out/'+n; shutil.rmtree(o,ignore_errors=True)
    p=subprocess.run([XL if src.endswith('xlsx') else sys.executable,'-B',S,src,'--out',o,*args],capture_output=True,text=True,encoding='utf-8')
    return n,p.returncode,p.stderr.strip()
def show(n,o=None,ll=170):
    f=json.load(open((o or 'out/'+n)+'/findings.json',encoding='utf-8'));e=f['extract'];t=f['time']
    print(f"  rows {f['rows_raw']}/{f['rows_clean']} path={e['records_path']} inc={e['possibly_incomplete']} {e['reason'] or ''} tot={e['reported_total']}")
    for c in f['columns'][:9]:print('  -',c['name'],c['role'],c['unit'],'miss',c['missing'],{k:v for k,v in c['stats'].items() if k in('min','max','median','sum')} or str(c['stats'])[:70])
    print('  time',t['column'],t['start'],t['end'],t['period'],t['periods'],t['zone'],'gaps',t['gaps'][:2])
    for k in('trends','group_trends'):
        for x in f[k][:5]:print('  ',k,x.get('group',''),x['series'],x['direction'],x['start_fit'],x['end_fit'],x['p_value'],x['autocorrelated'])
    print('  HP',str(f.get('hour_patterns'))[:200]);print('  out',f['outliers_total'],[(x['column'],x['row'],x['value'],x['expected'],x['score']) for x in f['outliers'][:4]],'P',f['period_outliers'][:2],'H',[(x['column'],x['count']) for x in f['heavy_tail']],'W',[x['series'] for x in f['weekday_patterns']],'Q',str(f['quality'])[:200])
    for x in f['limits'][:14]:print('  L',x[:ll])
if __name__=='__main__':
    src={x.split('.')[0]:'in/'+x for x in os.listdir('in')}
    for i in(4,5,6,8):src[f'J{i}']=f'http://127.0.0.1:8822/j{i}'
    ok={}
    with ThreadPoolExecutor(5) as ex:rs=list(ex.map(lambda n:one(n,src[n]),sorted(C)))
    for n,rc,err in rs:
        try: r=(rc==C[n]) if isinstance(C[n],int) else (rc==0 and bool(C[n](F(json.load(open(f'out/{n}/findings.json',encoding='utf-8'))))))
        except Exception as z: r=False;err+=repr(z)
        ok[n]=r
        if not r:
            print('\nFAIL',n,'rc',rc,err[:300])
            if rc==0:show(n)
    print(sum(ok.values()),'/',len(ok),{g:f"{sum(v for k,v in ok.items() if k[0]==g)}/{sum(k[0]==g for k in ok)}" for g in 'NDCLJPZ'})
