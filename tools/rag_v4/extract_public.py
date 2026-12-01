import os
import concurrent.futures as cf
import datetime as dt
import gzip
import hashlib
import json
import re
import time
import urllib.request
import urllib.error
from pathlib import Path
from bs4 import BeautifulSoup

BASE=Path(os.environ.get('YESVISA_RAG_EXTRACT_DIR', str(Path.cwd()/'yesvisa_rag_work'/'wp_extract')))
BASE.mkdir(parents=True,exist_ok=True)
INVENTORY=BASE.parent/'wp_inventory.json'
PUBLIC=BASE/'public'
PUBLIC.mkdir(exist_ok=True)
if not INVENTORY.exists():
    inventory_pages=[]
    for page_number in range(1,1001):
        url='https://yesvisa.org/wp-json/wp/v2/pages?per_page=100&status=publish&page='+str(page_number)+'&_fields=id,modified,link,title'
        req=urllib.request.Request(url,headers={'User-Agent':'YesVisa-KnowledgeIndexer/4.0 (+https://yesvisa.org/)'})
        with urllib.request.urlopen(req,timeout=25) as r: batch=json.load(r)
        inventory_pages.extend(batch)
        if len(batch)<100:break
    INVENTORY.write_text(json.dumps({'source':'public WordPress REST published pages','pages':inventory_pages},ensure_ascii=False,indent=2))
PAGES=json.loads(INVENTORY.read_text())['pages']
PRIORITY=[34,35,37,39,8312,8916,8929,11770,38,13229,4958,12702,13207,13000,13003,13068,12987,12981,12973,13901,13041,13376,13190,13004,8159,1149,19,12730,2607,59,60,3323]
PAGES.sort(key=lambda p: PRIORITY.index(p['id']) if p['id'] in PRIORITY else 999)

def body_text(body):
    s=BeautifulSoup(str(body),'lxml')
    for t in s.select('script,style,noscript,template,svg,nav,footer,form,button,[role="dialog"]'):
        t.decompose()
    for t in s.find_all(True):
        if t.parent is None: continue
        classes=' '.join(t.get('class',[]))
        if re.search(r'(?:^|[-_ ])(?:share|floating|sticky-cta|back-to-top|breadcrumb)(?:$|[-_ ])',classes):
            t.decompose()
    for row in s.find_all('tr'):
        if row.parent is not None:
            cells=row.find_all(['td','th'],recursive=False)
            row.replace_with('\n'+' | '.join(c.get_text(' ',strip=True) for c in cells)+'\n')
    for t in list(s.find_all(re.compile(r'^h[1-6]$'))):
        if t.parent is not None:
            t.replace_with('\n'+'#'*int(t.name[1])+' '+t.get_text(' ',strip=True)+'\n')
    for t in list(s.find_all(['p','li','summary','details','div','section','br','hr'])):
        if t.parent is not None:
            t.insert_before('\n')
            t.insert_after('\n')
    text=s.get_text(' ',strip=False)
    lines=[re.sub(r'[ \t\r\f\v]+',' ',line).strip() for line in text.split('\n')]
    return '\n'.join(line for line in lines if line)

def fetch(page):
    out=dict(page)
    out.update({'source_url':page['link'],'source_method':'public_https_get','requested_at':dt.datetime.now(dt.timezone.utc).isoformat(),'complete':False,'body_extracted':False})
    path=PUBLIC/f"{page['id']}.json"
    if path.exists():
        return json.loads(path.read_text())
    for attempt in range(2):
        try:
            req=urllib.request.Request(page['link'],headers={'User-Agent':'YesVisa-KnowledgeIndexer/4.0 (+https://yesvisa.org/)','Accept':'text/html','Accept-Encoding':'gzip'})
            with urllib.request.urlopen(req,timeout=25) as r:
                out['http_status']=r.status
                out['final_url']=r.geturl()
                out['response_headers']={k:v for k,v in r.headers.items() if k.lower() in ('content-type','last-modified','etag','x-robots-tag','cache-control','content-encoding')}
                raw=r.read(10_000_001)
                if r.headers.get('Content-Encoding')=='gzip':raw=gzip.decompress(raw)
                charset=r.headers.get_content_charset() or 'utf-8'
                html=raw.decode(charset,errors='replace')
            out['downloaded_bytes']=len(raw)
            out.pop('error',None)
            out['html_sha256']=hashlib.sha256(raw).hexdigest()
            (PUBLIC/f"{page['id']}.full.html").write_text(html)
            s=BeautifulSoup(html,'lxml')
            out['page_title']=s.title.get_text(' ',strip=True) if s.title else None
            out['canonical_url']=next((x.get('href') for x in s.find_all('link') if 'canonical' in x.get('rel',[])),None)
            out['robots']=[x.get('content','') for x in s.find_all('meta') if x.get('name','').lower() in ('robots','googlebot')]
            out['h1']=[x.get_text(' ',strip=True) for x in s.find_all('h1')]
            out['jsonld_count']=len(s.select('script[type="application/ld+json"]'))
            out['date_modified']=[x.get('content') or x.get('datetime') or x.get_text(' ',strip=True) for x in s.select('[property="article:modified_time"], time[itemprop="dateModified"]')]
            out['jsonld']=[]
            for script in s.select('script[type="application/ld+json"]'):
                try:out['jsonld'].append(json.loads(script.get_text()))
                except Exception:pass
            challenge=bool(re.search(r'One moment, please|Please wait while your request is being verified|Just a moment\.\.\.',out['page_title'] or '',re.I))
            body=s.find('main') or s.find('article')
            if not body or challenge or len(raw)>10_000_000:
                out['error']='verification_page' if challenge else ('missing_main_or_article' if not body else 'body_size_limit')
            else:
                main_html=str(body)
                text=body_text(body)
                (PUBLIC/f"{page['id']}.html").write_text(main_html)
                (PUBLIC/f"{page['id']}.txt").write_text(text)
                out.update({'complete':bool('</html>' in html.lower()),'body_extracted':True,'text_chars':len(text),'text_sha256':hashlib.sha256(text.encode()).hexdigest(),'body_html_file':f"public/{page['id']}.html",'body_text_file':f"public/{page['id']}.txt",'full_html_file':f"public/{page['id']}.full.html"})
            break
        except Exception as e:
            out['error']=f'{type(e).__name__}: {e}'
            if isinstance(e,urllib.error.HTTPError):
                out['http_status']=e.code
                if e.code in (401,403,404,429):break
            if attempt==0:time.sleep(.5)
    path.write_text(json.dumps(out,ensure_ascii=False,indent=2))
    return out

def main():
    results=[]
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        jobs={pool.submit(fetch,p):p for p in PAGES}
        for job in cf.as_completed(jobs):
            out=job.result();results.append(out)
            print(json.dumps({'progress':len(results),'total':len(PAGES),'id':out['id'],'status':out.get('http_status'),'complete':out['complete'],'chars':out.get('text_chars'),'error':out.get('error')},ensure_ascii=False),flush=True)
            if len(results)%10==0:
                (BASE/'public-manifest.json').write_text(json.dumps({'scope':'209 WordPress published Pages, inventory 2026-12-01; posts not included','source_method':'public_https_get','pages':results},ensure_ascii=False,indent=2))
    results.sort(key=lambda x:x['id'])
    (BASE/'public-manifest.json').write_text(json.dumps({'scope':'209 WordPress published Pages, inventory 2026-12-01; posts not included','source_method':'public_https_get','pages':results},ensure_ascii=False,indent=2))
    print(json.dumps({'finished':True,'total':len(results),'complete':sum(x['complete'] and x['body_extracted'] for x in results),'errors':[{k:x.get(k) for k in ['id','error','http_status']} for x in results if not x['body_extracted']]},ensure_ascii=False),flush=True)

if __name__=='__main__':main()
