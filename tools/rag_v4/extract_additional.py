import os
import concurrent.futures as cf
import hashlib
import json
import urllib.parse
import urllib.request
import xml.etree.ElementTree as E
from extract_public import BASE, PAGES, fetch

def norm(u):
    p=urllib.parse.urlsplit(u)
    return urllib.parse.unquote(p.path).rstrip('/')

post_inventory=BASE.parent/'site_api/posts-1.json'
if not post_inventory.exists():
    posts=[]
    for page_number in range(1,1001):
        url='https://yesvisa.org/wp-json/wp/v2/posts?per_page=100&status=publish&page='+str(page_number)+'&_fields=id,modified,link,title'
        req=urllib.request.Request(url,headers={'User-Agent':'YesVisa-KnowledgeIndexer/4.0 (+https://yesvisa.org/)'})
        with urllib.request.urlopen(req,timeout=25) as r: batch=json.load(r)
        posts.extend(batch)
        if len(batch)<100:break
    post_inventory.parent.mkdir(parents=True,exist_ok=True)
    post_inventory.write_text(json.dumps(posts,ensure_ascii=False,indent=2))
posts=json.loads(post_inventory.read_text())
known={norm(p['link']) for p in PAGES+posts}
extra=[]
ns={'s':'http://www.sitemaps.org/schemas/sitemap/0.9'}
for name in ['page-sitemap.xml','post-sitemap.xml']:
    sitemap_path=BASE.parent/'sitemap'/name
    if not sitemap_path.exists():
        sitemap_path.parent.mkdir(parents=True,exist_ok=True)
        with urllib.request.urlopen('https://yesvisa.org/'+name,timeout=25) as r: sitemap_path.write_bytes(r.read())
    root=E.fromstring(sitemap_path.read_text())
    for node in root.findall('s:url',ns):
        url=node.find('s:loc',ns).text
        if norm(url) not in known:
            lm=node.find('s:lastmod',ns)
            extra.append({'id':'sitemap-'+hashlib.sha256(url.encode()).hexdigest()[:12],'link':url,'modified':lm.text if lm is not None else None,'title':{},'inventory_source':name})
            known.add(norm(url))
for p in posts:p['post_type']='post'
pages=posts+extra
print(json.dumps({'additional':len(pages),'posts':len(posts),'sitemap_only':len(extra)}),flush=True)
results=[]
with cf.ThreadPoolExecutor(max_workers=2) as pool:
    for out in pool.map(fetch,pages):
        results.append(out)
        print(json.dumps({'additional_progress':len(results),'total':len(pages),'id':out['id'],'status':out.get('http_status'),'complete':out['complete'],'chars':out.get('text_chars'),'error':out.get('error')},ensure_ascii=False),flush=True)
        if len(results)%10==0:
            (BASE/'additional-manifest.json').write_text(json.dumps({'scope':'published posts and sitemap URLs missing from Page inventory','pages':results},ensure_ascii=False,indent=2))
(BASE/'additional-manifest.json').write_text(json.dumps({'scope':'published posts and sitemap URLs missing from Page inventory','pages':results},ensure_ascii=False,indent=2))
print(json.dumps({'additional_finished':True,'total':len(results),'complete':sum(x['complete'] and x['body_extracted'] for x in results),'errors':[{k:x.get(k) for k in ['id','error','http_status']} for x in results if not x['body_extracted']]},ensure_ascii=False),flush=True)

all_ids={p["id"] for p in PAGES+pages}
all_records=[json.loads(p.read_text()) for p in (BASE/"public").glob("*.json")]
all_records=[p for p in all_records if p["id"] in all_ids]
all_records.sort(key=lambda p:str(p["id"]))
(BASE/"crawl-manifest.json").write_text(json.dumps({"scope":"Published WordPress pages and posts plus sitemap union","total_records":len(all_records),"full_body_extracted_count":sum(p["complete"] and p["body_extracted"] for p in all_records),"pages":all_records},ensure_ascii=False,indent=2))
