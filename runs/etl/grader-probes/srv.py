import json,http.server,urllib.parse as u,datetime as dt
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s,*a):0
    def do_GET(s):
        p=u.urlparse(s.path); q=dict(u.parse_qsl(p.query)); h={}; c=200
        rec=lambda a,b:[{'id':i,'created':(dt.date(2025,1,1)+dt.timedelta(days=i//3)).isoformat(),'score':50+i*7%13} for i in range(a,b)]
        if p.path=='/j4': o={'offset':0,'limit':100,'total':240,'items':rec(0,100)}
        elif p.path=='/j5':
            n=int(q.get('page',1)); o=rec((n-1)*50,n*50)
            if n<3: h['Link']=f'<http://127.0.0.1:8822/j5?page={n+1}>; rel="next"'
        elif p.path=='/j6': o={'data':rec(0,60),'has_more':True}
        elif p.path=='/j8': o={'status':'error','message':'Invalid API key supplied','code':401}
        else: c=404;o={}
        b=json.dumps(o).encode(); s.send_response(c); s.send_header('Content-Type','application/json')
        for k,v in h.items(): s.send_header(k,v)
        s.end_headers(); s.wfile.write(b)
http.server.ThreadingHTTPServer(('127.0.0.1',8822),H).serve_forever()
