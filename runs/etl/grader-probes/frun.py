import run,json,os,sys
from run import F,one,show
from concurrent.futures import ThreadPoolExecutor
T=json.load(open('ft.json'));run.T=T
s=lambda x,c,k:x.st(c,'sum') is not None and abs(x.st(c,'sum')-T[k])<.05
rows=lambda x,c=None:{o['row'] for o in x.f['outliers'] if c in(None,o['column'])}
np=lambda x:not(x.f['trends'] or x.f['group_trends'] or x.f['outliers'] or x.f['period_outliers'] or x.f['heavy_tail'] or x.f['quality'] or x.f['extract']['possibly_incomplete'])
gt=lambda x:{(t['group'],t['direction']) for t in x.f['group_trends']}
C={'N1':lambda x:s(x,'Price','N1'),'N2':lambda x:s(x,'Net','N2'),'N3':lambda x:s(x,'mg_per_l','N3'),'N4':lambda x:s(x,'habitants','N4'),'N5':lambda x:s(x,'high','N5'),
'D1':lambda x:x.t('2023-01','2024-12','month') and x.tr('Subscribers','up'),'D2':lambda x:x.t('2025-01-01','2025-02-19') and not x.f['trends'],'D3':lambda x:x.lim('ordered.*(month|day|ambig)'),'D4':lambda x:x.f['time']['period']=='week' and x.tr('units','down'),'D5':lambda x:x.t('2025-01-15 00','2025-02-03 23') and not x.f['trends'],
'C1':lambda x:rows(x)=={334} and x.f['outliers'][0]['id'] in('90333',90333),'C2':lambda x:x.role('number_of_rooms')==x.role('store_count')=='number' and np(x),'C3':lambda x:x.f['time']['column']=='order_date' and x.lim('ship_date'),
'C4':lambda x:x.tr('web','up') and x.tr('store','down'),'C5':lambda x:'Email' in x.f['sensitive_columns'] and 'user1' not in json.dumps(x.f) and np(x),
'L1':lambda x:x.f['rows_clean']==31 or x.lim('Zoe'),'L2':lambda x:x.f['rows_clean']==41 or x.lim('Zimmer'),'L3':lambda x:x.f['rows_clean']==20 and s(x,'Deposits','L3'),'L4':lambda x:x.f['rows_clean']==60 and s(x,'Visits','L4') and x.f['time']['periods']>5,'L5':lambda x:x.f['rows_clean']==36 and s(x,'Sales','L5'),
'J1':lambda x:x.f['extract']['possibly_incomplete'],'J2':lambda x:not x.f['extract']['possibly_incomplete'] and x.f['rows_clean']==80,'J3':lambda x:x.f['rows_clean']==80 and s(x,'qty','J3'),'J4':lambda x:x.f['extract']['possibly_incomplete'] and x.f['rows_clean']==80,'J5':lambda x:x.f['rows_clean']in(30,90) and x.lim('orders'),
'P1':lambda x:1201 in rows(x),'P2':lambda x:(x.f['outliers_total'].get('latency_ms')==6 and rows(x)<=set(range(501,507))) or any('2025-02-23' in p['period'] for p in x.f['period_outliers']),
'P3':lambda x:x.f['outliers_total'].get('sales')==5 and rows(x)==set(range(171,176)),'P4':lambda x:24*31+4 in rows(x) and len(rows(x))<4,'P5':lambda x:gt(x)>={('Blue','up'),('Gold','down')} and bool(x.f['weekday_patterns']),
'P6':lambda x:208 in rows(x),'P7':lambda x:x.tr('users','up') and not x.f['outliers'],'P8':lambda x:x.lim('one step|jump'),'P9':lambda x:any('2025-05-01' in p['period'] for p in x.f['period_outliers']) or x.lim('2025-05-01'),'P10':lambda x:41 in rows(x,'age') and 91 in rows(x,'temp_c'),
'Z1':np,'Z2':np,'Z3':np,'Z4':np,'Z5':np,'Z6':np}
if __name__=='__main__':
    src={x.split('.')[0]:'f/'+x for x in os.listdir('f')};ok={}
    with ThreadPoolExecutor(5) as ex:rs=list(ex.map(lambda n:one(n,src[n],(),'fo/'+n),C))
    for n,rc,e in rs:
        try:ok[n]=rc==0 and bool(C[n](F(json.load(open(f'fo/{n}/findings.json',encoding='utf-8')))))
        except Exception as z:ok[n]=False;e+=repr(z)
        if not ok[n]:
            print('\nFAIL',n,rc,e[:300])
            if rc==0:show(n,'fo/'+n)
    print(sum(ok.values()),'/',len(ok),{g:f"{sum(v for k,v in ok.items() if k[0]==g)}/{sum(k[0]==g for k in ok)}" for g in 'NDCLJPZ'})
