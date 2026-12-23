"""Build public pages from a retained catalogue; never use restricted Spotify API data."""
import json, os, re, shutil, sys, urllib.request, urllib.parse, datetime, html, xml.etree.ElementTree as ET
from pathlib import Path
from bs4 import BeautifulSoup as B
ROOT=Path(__file__).resolve().parents[1]; CAT=ROOT/'automation/catalogue.json'; BASE='https://vrshan.in'; OUT=Path(sys.argv[1]).resolve(); rows=json.loads(CAT.read_text()); esc=html.escape

def get(url):
 if not url.startswith('https://'): raise ValueError('HTTPS required')
 with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'vrshan-site/1.0 (vrshan.muzic@gmail.com)'}),timeout=35) as r: return json.load(r)
def norm(s): return re.sub('[^a-z0-9]','',s.lower())
def validurl(s): return isinstance(s,str) and s.startswith('https://') and bool(urllib.parse.urlsplit(s).hostname)
def merge(items):
 for x in items:
  title=x['title'].strip(); date=x['release_date']; key=norm(title)
  if not key or not re.fullmatch(r'\d{4}(-\d{2}){0,2}',date) or date>datetime.date.today().isoformat(): continue
  old=next((r for r in rows if norm(r['title'])==key),None)
  if old: continue # preserve manually curated records
  slug=re.sub('[^a-z0-9]+','-',title.lower()).strip('-'); slug=slug or key
  if any(r['id']==slug for r in rows): continue
  links={k:v for k,v in x.get('links',{}).items() if validurl(v)}
  cover=x.get('cover',''); cover=cover if validurl(cover) else ''
  rows.append(dict(id=slug,title=title,release_date=date,cover=cover,links=links,kind=x.get('kind','release')))
feed=os.getenv('RELEASE_FEED_URL',''); mbid=os.getenv('MUSICBRAINZ_ARTIST_ID','')
if feed: merge(get(feed)) # only owner-authorized feed, including artwork publication rights
if mbid:
 if not re.fullmatch(r'[a-f0-9-]{36}',mbid): raise ValueError('Invalid MusicBrainz artist ID')
 import time
 offset=0
 while True:
  data=get('https://musicbrainz.org/ws/2/release-group?'+urllib.parse.urlencode({'artist':mbid,'fmt':'json','limit':100,'offset':offset}))
  groups=data['release-groups']; merge([dict(title=g['title'],release_date=g.get('first-release-date',''),links={'MusicBrainz':'https://musicbrainz.org/release-group/'+g['id']},kind='release') for g in groups if g.get('primary-type') in ('Single','Album','EP')]);offset+=len(groups)
  if not groups or offset>=data['release-group-count']: break
  time.sleep(1.2)
rows.sort(key=lambda r:r['release_date'],reverse=True)
CAT.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n')
if OUT.exists(): shutil.rmtree(OUT)
shutil.copytree(ROOT,OUT,ignore=shutil.ignore_patterns('.git','.github','automation','SETUP.md','README.md','__pycache__'))
def cover(r): return r['cover'] or '/artist-portrait.webp'
def links(r): return ''.join(f'<a href="{esc(v,quote=True)}" rel="noopener noreferrer">{esc(k)}</a> ' for k,v in r['links'].items())
def card(r,home=False):
 image=f'<img loading="lazy" src="{esc(cover(r),quote=True)}" alt="{esc(r["title"]+" cover artwork" if r["cover"] else "vrshan artist portrait",quote=True)}">'
 page='/music/'+r['id']+'/'
 if home:return f'<article class="record" data-release-date="{r["release_date"]}">{image}<div class="recordbody"><small>{r["release_date"]} / MUSIC</small><h4>{esc(r["title"])}</h4><div class="recordlinks">{links(r)}<a href="{page}">Release details ↗</a></div></div></article>'
 return f'<article id="{r["id"]}">{image}<h2><a href="{page}">{esc(r["title"])}</a></h2><p>{r["release_date"]}</p><div class="links">{links(r)}</div></article>'
def schema(r):
 d={'@type':'MusicRecording' if r['kind']=='song' else 'MusicAlbum','@id':BASE+'/music/'+r['id']+'/#release','name':r['title'],'byArtist':{'@id':BASE+'/#artist'},'url':BASE+'/music/'+r['id']+'/'}
 if r['release_date']:d['datePublished']=r['release_date']
 if r['cover']:d['image']=BASE+r['cover'] if r['cover'].startswith('/') else r['cover']
 return d
def js(o):return json.dumps(o,ensure_ascii=True).replace('<','\\u003c')
def update_graph(s):
 for tag in s.select('script[type="application/ld+json"]'):
  d=json.loads(tag.string); graph=d.get('@graph',[])
  for node in graph:
   if node.get('@id')==BASE+'/#discography':node['itemListElement']=[{'@type':'ListItem','position':i+1,'item':schema(r)} for i,r in enumerate(rows)]
  tag.string=js(d)
home=B((OUT/'index.html').read_text(),'html.parser'); root=home.select_one('#records'); existing={norm(a.h4.text):a for a in root.select('article.record')};root.clear()
for r in rows:
 a=existing.get(norm(r['title'])) or B(card(r,True),'html.parser').article
 a['data-release-date']=r['release_date'];root.append(a)
for tag in home.find_all('script'):
 t=tag.string or ''
 if 'const tr=[' in t:
  start=t.index('const tr=')+len('const tr=');end=t.index('; const rs=',start); tracks=[dict(name=r['title'],url=next(iter(r['links'].values()),'/music/'+r['id']+'/'),art=cover(r)) for r in rows];t=t[:start]+js(tracks)+t[end:];t=re.sub(r'const ordered=\[\.\.\.tr\]\.sort\(.*?\);function radioUpdate','const ordered=[...tr];function radioUpdate',t,count=1);tag.string=t
 elif 'function apply(rows)' in t: tag.string=t.replace("card.dataset.releaseDate=dates[key]||''","card.dataset.releaseDate=card.dataset.releaseDate||dates[key]||''")
update_graph(home);(OUT/'index.html').write_text(str(home))
music=B((OUT/'music/index.html').read_text(),'html.parser'); grid=music.select_one('.grid');grid.clear()
for r in rows:grid.append(B(card(r),'html.parser').article)
update_graph(music);(OUT/'music/index.html').write_text(str(music))
style=music.style.text
for r in rows:
 folder=OUT/'music'/r['id'];folder.mkdir(exist_ok=True); url=BASE+'/music/'+r['id']+'/'; title=esc(r['title']+' — vrshan'); description=esc('Explore '+r['title']+' by vrshan, independent music artist from India.',quote=True)
 (folder/'index.html').write_text(f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><meta name="description" content="{description}"><link rel="canonical" href="{url}"><link rel="icon" href="/favicon.svg"><style>{style}</style><script type="application/ld+json">{js(dict(schema(r),**{"@context":"https://schema.org"}))}</script></head><body><nav><a href="/">vrshan</a><a href="/music/">All music</a><a href="/about/">About</a></nav><h1>{title}</h1>{card(r)}<footer><a href="/music/">Explore the full catalogue</a></footer></body></html>')
ns='http://www.sitemaps.org/schemas/sitemap/0.9'; im='http://www.google.com/schemas/sitemap-image/1.1';ET.register_namespace('',ns);ET.register_namespace('image',im); tree=ET.parse(OUT/'sitemap.xml'); rt=tree.getroot()
for r in rows:
 u=ET.SubElement(rt,'{'+ns+'}url');ET.SubElement(u,'{'+ns+'}loc').text=BASE+'/music/'+r['id']+'/'
 if r['cover']:
  image=ET.SubElement(u,'{'+im+'}image');ET.SubElement(image,'{'+im+'}loc').text=BASE+r['cover'] if r['cover'].startswith('/') else r['cover']
tree.write(OUT/'sitemap.xml',encoding='utf-8',xml_declaration=True)
print('Built',len(rows),'releases')
