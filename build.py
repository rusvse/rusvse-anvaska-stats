import json,re,sys,pathlib,datetime
from urllib.parse import quote
def aggregate(sheets):
    out=[]
    statuses=['В работе','Замер','ПТО','АОСР','СК','','Н/П']
    for name,rows in sheets:
        cols=[j for j,x in enumerate(rows[3]) if j>=2 and str(x).strip().isdigit()]
        groups=[]
        tasks=[]
        for r in rows[5:]:
            if len(r)<2 or not r[1]: continue
            if r[1].startswith('#'):
                title=re.sub(r'^#\d+_', '',r[1].split('—')[0]).replace('_',' ').strip().capitalize()
                groups.append([title,[0]*7])
                continue
            marks=''
            for j in cols:
                s=str(r[j] or '').strip() if j<len(r) else ''
                groups[-1][1][statuses.index(s)]+=1
                marks+=str(statuses.index(s))
            tasks.append([len(groups)-1,r[1],marks])
        out.append([name.replace('_',', '),len(cols),groups,[str(rows[3][j]) for j in cols],tasks])
    return out

def live():
    import os,google.auth
    from google.auth.transport.requests import AuthorizedSession
    auth,_=google.auth.default(scopes=['https://www.googleapis.com/auth/spreadsheets.readonly'])
    session=AuthorizedSession(auth)
    base='https://sheets.googleapis.com/v4/spreadsheets/'+os.environ['SHEET_ID']
    def fetch(path,params):
        res=session.get(base+path,params=params,timeout=25)
        res.raise_for_status()
        return res.json()
    tabs=fetch('',{'fields':'sheets(properties(title,hidden,sheetId))'})['sheets']
    allowed=set(map(int,os.environ['SHEET_GIDS'].split(',')))
    names=[t['properties']['title'] for t in tabs if not t['properties'].get('hidden') and t['properties']['sheetId'] in allowed]
    if len(names)!=len(allowed): raise ValueError('Проверьте доступность вкладок')
    return [(n,fetch('/values/'+quote("'"+n.replace("'","''")+"'!A1:ZZ500",safe=''),{'valueRenderOption':'UNFORMATTED_VALUE'})['values']) for n in names]
if __name__=='__main__':
    data=aggregate(json.load(open(sys.argv[1])) if len(sys.argv)>1 else live())
    if not data: raise ValueError('Нет доступных объектов')
    stamp=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=3))).strftime('%d.%m.%Y %H:%M МСК')
    html=pathlib.Path('template.html').read_text().replace('STAMP',stamp).replace('DATA_JSON',json.dumps(data,ensure_ascii=False).replace('<',r'\u003c'))
    pathlib.Path('index.tmp').write_text(html)
    pathlib.Path('index.tmp').replace('index.html')
    for n,c,g,*_ in data: print(n,c,len(g),list(map(sum,zip(*(a for _,a in g)))))
