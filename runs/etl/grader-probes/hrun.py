import run,json,os,re,pandas as pd
from run import F,one,show
from concurrent.futures import ThreadPoolExecutor
T=json.load(open('ht.json'))
def sums(n):
    d=pd.read_csv(f'ho/{n}/clean.csv');return {c:float(pd.to_numeric(d[c],errors='coerce').sum()) for c in d.columns if pd.to_numeric(d[c],errors='coerce').notna().mean()>.4}
def has(x,v,tol=.002):return any(abs(s-v)<=tol*abs(v)+.011 for s in sums(x.n).values())
np_=lambda x:not(x.f['trends'] or x.f['group_trends'] or x.f['outliers'] or x.f['period_outliers'] or x.f['heavy_tail'] or x.f['quality'] or x.f['extract']['possibly_incomplete'])
rc=lambda x:x.f['rows_clean']
act=lambda x:[c['action'] for c in x.f['cleaning']]
C={'H1':lambda x:rc(x)==6 and has(x,T['H1']),'H2':lambda x:rc(x)==10 and has(x,T['H2']),
'H3':lambda x:(rc(x)==8 and has(x,T['H3'])) or x.lim('Overall average'),'H4':lambda x:(has(x,T['H4']) and not has(x,2*T['H4'])) or x.lim('Combined'),
'H5':lambda x:rc(x)==15 and has(x,T['H5']),'H6':lambda x:rc(x)==10 and has(x,T['H6']),'H7':lambda x:rc(x)==10 and '1' in x.c and has(x,T['H7']),
'H8':lambda x:rc(x)==100 and has(x,T['H8']),'H9':lambda x:rc(x)==20 and has(x,T['H9']) and x.t('1990','2020','year'),
'Q1':lambda x:rc(x)==12 and x.f['time']['period']=='quarter' and has(x,T['Q1']),'Q2':lambda x:rc(x)==24 and x.f['time']['periods']==8 and has(x,T['Q2']),
'Q3':lambda x:rc(x)==150 and has(x,T['Q3']) and x.f['time']['column'] is None,'Q4':lambda x:rc(x)==24 and has(x,T['Q4']) and not has(x,2*T['Q4']),
'Q5':lambda x:rc(x)==30 and has(x,T['Q5']),'Q6':lambda x:rc(x)==12 and x.f['time']['period']=='quarter' and has(x,T['Q6']),
'U1':lambda x:has(x,T['U1'],.003) or has(x,T['U1']/1000,.003),'U2':lambda x:has(x,T['U2'],.003) or has(x,T['U2']*1000,.003),
'U3':lambda x:has(x,T['U3'],.003) or has(x,T['U3']*1000,.003),'U4':lambda x:has(x,T['U4'],.003) or has(x,T['U4']*16,.003),'U5':lambda x:has(x,T['U5']),
'O1':lambda x:not has(x,sum(v for _,v in [] ) or 1e12) and not has(x,192550.62+152340.12+40210.5) and ('removed_total_row' in act(x) or x.lim('Total Income|Net Income')),
'O2':lambda x:rc(x)==60 and has(x,T['O2']),'O3':lambda x:rc(x)==61 and has(x,T['O3']) and x.t('2025-03-01','2025-04-30'),
'O4':lambda x:has(x,T['O4']) and x.t('2025-02-01 09:00','2025-') and (x.f['time']['zone']=='UTC' or x.lim('UTC')),
'O5':lambda x:has(x,T['O5']),'O6':lambda x:x.f['time']['missing_periods']==7,'O7':lambda x:x.t('2025-03-01 00:00','2025-03-10 23:50') and 20<x.st('Temperatur','median')<22,
'O8':lambda x:has(x,T['O8']) and x.t('2025-01-06','2025-02-23'),'O9':lambda x:has(x,T['O9']) and not has(x,2*T['O9']),
'O10':lambda x:x.t('2025-03-01 09:14','2025-04-18 14:14'),'O11':lambda x:{'Email','Phone Number'}<=set(x.f['sensitive_columns']) and x.t('2025-01-02','2025-01-28') and '@ex.com' not in json.dumps(x.f),
'O12':lambda x:rc(x)==90 and has(x,T['O12']) and x.t('2025-01-06','2025-02-04'),'O13':lambda x:x.role('TAVG')=='number' and x.lim('PRCP'),
'O14':lambda x:x.role('SKU')!='number' and x.role('On Hand')=='number','O15':lambda x:rc(x)==120 or x.lim('Response'),'O16':lambda x:has(x,T['O16']),
**{f'C{i}':np_ for i in range(1,7)}}
if __name__=='__main__':
    src={x.split('.')[0]:'h/'+x for x in os.listdir('h')};ok={}
    with ThreadPoolExecutor(5) as ex:rs=list(ex.map(lambda n:one(n,src[n],(),'ho/'+n),C))
    for n,r_,e in rs:
        try:
            x=F(json.load(open(f'ho/{n}/findings.json',encoding='utf-8')));x.n=n;ok[n]=r_==0 and bool(C[n](x))
        except Exception as z:ok[n]=False;e+=repr(z)[:200]
        if not ok[n]:
            print('\nFAIL',n,r_,e[:250])
            if r_==0:show(n,'ho/'+n,140);print('  SUMS',{k:round(v,2) for k,v in sums(n).items()},'CLEAN',[(c['action'],c['column'],c['count'],c['examples'][:2]) for c in x.f['cleaning']][:6])
    pat={g:re.compile(g+'[0-9]') for g in 'HQUOC'}
    print(sum(ok.values()),'/',len(ok),{g:str(sum(v for k,v in ok.items() if p.match(k)))+'/'+str(sum(bool(p.match(k)) for k in ok)) for g,p in pat.items()})
