import run,json,os,re,pandas as pd
from run import F,one,show
from concurrent.futures import ThreadPoolExecutor
T=json.load(open('gt.json'))
def sums(n):
    d=pd.read_csv(f'go/{n}/clean.csv');return {c:float(pd.to_numeric(d[c],errors='coerce').sum()) for c in d.columns if pd.to_numeric(d[c],errors='coerce').notna().mean()>.5}
def has(x,v,tol=.002):return any(abs(s-v)<=tol*abs(v)+.01 for s in sums(x.n).values())
np_=lambda x:not(x.f['trends'] or x.f['group_trends'] or x.f['outliers'] or x.f['period_outliers'] or x.f['heavy_tail'] or x.f['quality'] or x.f['extract']['possibly_incomplete'])
rows=lambda x:{o['row'] for o in x.f['outliers']}
gt=lambda x:{(t['group'],t['direction']) for t in x.f['group_trends']}
def mean_any(x,v,tol=.01):
    d=pd.read_csv(f'go/{x.n}/clean.csv');return any(abs(pd.to_numeric(d[c],errors='coerce').mean()-v)<tol*v for c in d.columns if pd.to_numeric(d[c],errors='coerce').notna().mean()>.5)
C={'R1':lambda x:x.f['rows_clean']==20 and has(x,T['R1']) and not has(x,2*T['R1']),
'R2':lambda x:x.f['rows_clean']==36 and has(x,T['R2']),
'R3':lambda x:x.f['rows_clean']==24 and has(x,T['R3']) and x.f['time']['period']=='quarter' and x.f['time']['periods']==12,
'R4':lambda x:x.f['time']['column'] is None and (sum(sums(x.n).get(k,0) for k in '12345')==T['R4'] or has(x,T['R4'])),
'R5':lambda x:(has(x,T['R5']) and not has(x,2*T['R5'])) or x.lim('All clinics'),
'R6':lambda x:has(x,T['R6r']) and has(x,T['R6c']) and not has(x,T['R6r']+T['R6c']) and x.t('2024-01','2024-12','month'),
'J1':lambda x:x.t('2025-01-06 00:00','2025-02-04 21:00') and x.f['rows_clean']==160,
'J2':lambda x:x.role('Hours')=='number' and has(x,T['J2']) and x.f['time']['column']=='Date',
'J3':lambda x:x.t('2024-03-04 00:00','2024-03-23 23:00') and bool(x.f['hour_patterns']),
'U1':lambda x:has(x,T['U1'],.003) or has(x,T['U1']/0.45359237,.003),
'U2':lambda x:has(x,T['U2'],.003) or has(x,T['U2']/1000,.003),
'U3':lambda x:has(x,T['U3'],.003) or has(x,T['U3']/1.609344,.003),
'U4':lambda x:x.lim(r'curren|€|EUR'),
'U5':lambda x:x.lim(r'MB|GB|unit'),
'U6':lambda x:mean_any(x,T['U6']) or mean_any(x,T['U6']*9/5+32) or x.lim(r'°|temperat|unit'),
'M1':lambda x:has(x,T['M1v']) and x.f['rows_clean']==60,
'M2':lambda x:has(x,T['M2']) and not has(x,2*T['M2']),
'M3':lambda x:x.f['rows_clean']==270 and has(x,T['M3']),
'M4':lambda x:x.f['rows_clean']==180 and has(x,T['M4']),
'DT1':lambda x:x.t('2024-03-04','2024-04-17') and x.f['time']['missing_periods']==0 and x.c['received']['missing']==0,
'DT2':lambda x:x.t('2024-01-01','2024-02-29'),'DT3':lambda x:x.t('2024-03-04','2024-04-12'),'DT4':lambda x:x.t('2024-03-04 14:30','2024-03-24 08:30'),
'DT5':lambda x:x.t('2024-03-04','2024-04-12'),'DT6':lambda x:x.t('2024-03-04','2024-04-12'),'DT7':lambda x:x.t('2024-01-01','2024-02-29'),
'DT8':lambda x:x.t('2024-03-04 02:30','2024-04-12 20:30') and x.f['rows_clean']==160,
'DT9':lambda x:x.f['time']['zone']=='mixed' or x.lim('mixed|zone'),
'T1':lambda x:x.f['rows_clean']==400 and has(x,T['T1']) and x.f['time']['column']=='order_date' and np_(x),
'T2':lambda x:x.t('2021-01','2023-12','month'),
'T3':lambda x:x.f['time']['column']=='sale_date' and x.f['rows_clean']==120,
'T4':lambda x:x.f['rows_clean']==30 and has(x,T['T4']) and x.f['time']['column'] is None,
'P1':lambda x:x.f['rows_clean']==50 and ('S','down') in gt(x),
'P2':lambda x:any(o['value']==2000 for o in x.f['outliers']) and x.f['rows_clean']==96,
'P3':lambda x:bool(x.f['weekday_patterns']) and bool(x.f['hour_patterns']) and 24*47+15 in rows(x),
**{f'Z{i}':np_ for i in range(1,7)}}
if __name__=='__main__':
    src={x.split('.')[0]:'g/'+x for x in os.listdir('g')};ok={}
    with ThreadPoolExecutor(5) as ex:rs=list(ex.map(lambda n:one(n,src[n],(),'go/'+n),C))
    for n,rc,e in rs:
        try:
            x=F(json.load(open(f'go/{n}/findings.json',encoding='utf-8')));x.n=n;ok[n]=rc==0 and bool(C[n](x))
        except Exception as z:ok[n]=False;e+=repr(z)[:200]
        if not ok[n]:
            print('\nFAIL',n,rc,e[:300])
            if rc==0:show(n,'go/'+n,140);print('  SUMS',{k:round(v,2) for k,v in sums(n).items()},'CLEAN',[(c['action'],c['column'],c['count']) for c in x.f['cleaning']][:6])
    G={'R':'R','J':'J','U':'U','M':'M','D':'DT','T':'T','P':'P','Z':'Z'}
    pat={g:re.compile(g+'[0-9]') for g in ['R','J','U','M','DT','T','P','Z']}
    print(sum(ok.values()),'/',len(ok),{g:str(sum(v for k,v in ok.items() if p.match(k)))+'/'+str(sum(bool(p.match(k)) for k in ok)) for g,p in pat.items()})