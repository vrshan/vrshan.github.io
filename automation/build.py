"""Build public pages from a retained catalogue; never use restricted Spotify API data."""

import json
import os
import re
import shutil
import sys
import time
import urllib.request
import urllib.parse
import urllib.error
import datetime
import html
import xml.etree.ElementTree as ET

from pathlib import Path
from bs4 import BeautifulSoup as B

ROOT = Path(__file__).resolve().parents[1]
CAT = ROOT / 'automation/catalogue.json'
BASE = 'https://vrshan.in'
OUT = Path(sys.argv[1]).resolve()

rows = json.loads(CAT.read_text(encoding='utf-8'))
esc = html.escape


# AUTOMATIC API RETRY AND FALLBACK

def get(url):
    if not url.startswith('https://'):
        raise ValueError('HTTPS required')

    for attempt in range(5):
        try:
            request = urllib.request.Request(
                url,
                headers={
                    'User-Agent':
                    'vrshan-site/1.1 (vrshan.muzic@gmail.com)',
                    'Accept': 'application/json'
                }
            )

            with urllib.request.urlopen(
                request, timeout=35
            ) as response:
                return json.load(response)

        except (
            urllib.error.URLError,
            TimeoutError,
            json.JSONDecodeError
        ) as error:

            print(
                f'API attempt {attempt + 1}/5 failed: {error}',
                flush=True
            )

            if isinstance(error, urllib.error.HTTPError):
                if error.code not in (
                    408, 429, 500, 502, 503, 504
                ):
                    break

            if attempt < 4:
                delay = 5 * (2 ** attempt)

                if isinstance(error, urllib.error.HTTPError):
                    retry_after = error.headers.get(
                        'Retry-After', ''
                    )

                    if retry_after.isdigit():
                        delay = max(delay, int(retry_after))

                print(f'Retrying in {delay} seconds...')
                time.sleep(delay)

    print(
        'API unavailable. Continuing with saved catalogue.',
        flush=True
    )
    return None


# CATALOGUE UTILITIES

def norm(s):
    return re.sub('[^a-z0-9]', '', s.lower())


def validurl(s):
    return (
        isinstance(s, str)
        and s.startswith('https://')
        and bool(urllib.parse.urlsplit(s).hostname)
    )


def merge(items):
    for x in items:
        title = x['title'].strip()
        date = x['release_date']
        key = norm(title)

        if (
            not key
            or not re.fullmatch(r'\d{4}(-\d{2}){0,2}', date)
            or date > datetime.date.today().isoformat()
        ):
            continue

        old = next(
            (
                r for r in rows
                if norm(r['title']) == key
            ),
            None
        )

        if old:
            continue

        slug = re.sub(
            '[^a-z0-9]+', '-', title.lower()
        ).strip('-')

        slug = slug or key

        if any(r['id'] == slug for r in rows):
            continue

        links = {
            k: v
            for k, v in x.get('links', {}).items()
            if validurl(v)
        }

        cover = x.get('cover', '')
        cover = cover if validurl(cover) else ''

        rows.append(
            dict(
                id=slug,
                title=title,
                release_date=date,
                cover=cover,
                links=links,
                kind=x.get('kind', 'release')
            )
        )

        print(f'New release discovered: {title}')


# AUTOMATIC RELEASE DISCOVERY

feed = os.getenv('RELEASE_FEED_URL', '')
mbid = os.getenv('MUSICBRAINZ_ARTIST_ID', '')

if feed:
    feed_data = get(feed)

    if isinstance(feed_data, list):
        merge(feed_data)
    else:
        print('Release feed unavailable. Keeping catalogue.')


if mbid:
    if not re.fullmatch(
        r'[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-'
        r'[a-f0-9]{4}-[a-f0-9]{12}',
        mbid
    ):
        raise ValueError('Invalid MusicBrainz artist ID')

    offset = 0

    while True:

        url = (
            'https://musicbrainz.org/ws/2/release-group?'
            + urllib.parse.urlencode({
                'artist': mbid,
                'fmt': 'json',
                'limit': 100,
                'offset': offset
            })
        )

        data = get(url)

        if (
            not isinstance(data, dict)
            or 'release-groups' not in data
            or 'release-group-count' not in data
        ):
            print(
                'MusicBrainz unavailable. '
                'Keeping existing releases.'
            )
            break

        groups = data['release-groups']

        merge([
            dict(
                title=g['title'],
                release_date=g.get(
                    'first-release-date', ''
                ),
                links={
                    'MusicBrainz':
                    'https://musicbrainz.org/release-group/'
                    + g['id']
                },
                kind='release'
            )
            for g in groups
            if g.get('primary-type') in (
                'Single', 'Album', 'EP'
            )
        ])

        offset += len(groups)

        if (
            not groups
            or offset >= data['release-group-count']
        ):
            break

        time.sleep(1.2)


# SAVE AND PROTECT CATALOGUE

rows.sort(
    key=lambda r: r['release_date'],
    reverse=True
)

if not rows:
    raise RuntimeError(
        'Catalogue is empty. Build stopped to protect website.'
    )

temporary_catalogue = CAT.with_suffix('.json.tmp')

temporary_catalogue.write_text(
    json.dumps(
        rows,
        ensure_ascii=False,
        indent=2
    ) + '\n',
    encoding='utf-8'
)

temporary_catalogue.replace(CAT)

print(f'Catalogue contains {len(rows)} releases.')


# PREPARE WEBSITE BUILD

if OUT == ROOT or ROOT in OUT.parents:
    raise ValueError(
        'Build output must be outside the repository.'
    )

if OUT.exists():
    shutil.rmtree(OUT)

shutil.copytree(
    ROOT,
    OUT,
    ignore=shutil.ignore_patterns(
        '.git',
        '.github',
        'automation',
        'SETUP.md',
        'README.md',
        '__pycache__'
    )
)


# RELEASE ARTWORK AND LINKS

def cover(r):
    return r['cover'] or '/artist-portrait.webp'


def links(r):
    return ''.join(
        f'<a href="{esc(v, quote=True)}" '
        f'rel="noopener noreferrer">{esc(k)}</a> '
        for k, v in r['links'].items()
    )


def card(r, home=False):

    alt = (
        r['title'] + ' cover artwork'
        if r['cover']
        else 'vrshan artist portrait'
    )

    image = (
        f'<img loading="lazy" '
        f'src="{esc(cover(r), quote=True)}" '
        f'alt="{esc(alt, quote=True)}">'
    )

    page = '/music/' + r['id'] + '/'

    if home:
        return (
            f'<article class="record" '
            f'data-release-date="{r["release_date"]}">'
            f'{image}'
            f'<div class="recordbody">'
            f'<small>{r["release_date"]} / MUSIC</small>'
            f'<h4>{esc(r["title"])}</h4>'
            f'<div class="recordlinks">'
            f'{links(r)}'
            f'<a href="{page}">Release details ↗</a>'
            f'</div></div></article>'
        )

    return (
        f'<article id="{r["id"]}">'
        f'{image}'
        f'<h2><a href="{page}">'
        f'{esc(r["title"])}</a></h2>'
        f'<p>{r["release_date"]}</p>'
        f'<div class="links">{links(r)}</div>'
        f'</article>'
    )


# STRUCTURED SEO DATA

def schema(r):

    d = {
        '@type': (
            'MusicRecording'
            if r['kind'] == 'song'
            else 'MusicAlbum'
        ),
        '@id': (
            BASE + '/music/' + r['id'] + '/#release'
        ),
        'name': r['title'],
        'byArtist': {
            '@id': BASE + '/#artist'
        },
        'url': BASE + '/music/' + r['id'] + '/'
    }

    if r['release_date']:
        d['datePublished'] = r['release_date']

    if r['cover']:
        d['image'] = (
            BASE + r['cover']
            if r['cover'].startswith('/')
            else r['cover']
        )

    return d


def js(o):
    return json.dumps(
        o,
        ensure_ascii=True
    ).replace('<', '\\u003c')


def update_graph(s):

    for tag in s.select(
        'script[type="application/ld+json"]'
    ):

        d = json.loads(tag.string)
        graph = d.get('@graph', [])

        for node in graph:

            if node.get('@id') == BASE + '/#discography':

                node['itemListElement'] = [
                    {
                        '@type': 'ListItem',
                        'position': i + 1,
                        'item': schema(r)
                    }
                    for i, r in enumerate(rows)
                ]

        tag.string = js(d)


# UPDATE HOMEPAGE DISCOGRAPHY

home = B(
    (OUT / 'index.html').read_text(encoding='utf-8'),
    'html.parser'
)

root = home.select_one('#records')

existing = {
    norm(a.h4.text): a
    for a in root.select('article.record')
}

root.clear()

for r in rows:

    a = (
        existing.get(norm(r['title']))
        or B(card(r, True), 'html.parser').article
    )

    a['data-release-date'] = r['release_date']
    root.append(a)


# UPDATE VRSHAN RADIO

for tag in home.find_all('script'):

    t = tag.string or ''

    if 'const tr=[' in t:

        start = t.index('const tr=') + len('const tr=')
        end = t.index('; const rs=', start)

        tracks = [
            dict(
                name=r['title'],
                url=next(
                    iter(r['links'].values()),
                    '/music/' + r['id'] + '/'
                ),
                art=cover(r)
            )
            for r in rows
        ]

        t = t[:start] + js(tracks) + t[end:]

        t = re.sub(
            r'const ordered=\[\.\.\.tr\]\.sort\(.*?\);function radioUpdate',
            'const ordered=[...tr];function radioUpdate',
            t,
            count=1
        )

        tag.string = t

    elif 'function apply(rows)' in t:

        tag.string = t.replace(
            "card.dataset.releaseDate=dates[key]||''",
            "card.dataset.releaseDate="
            "card.dataset.releaseDate||dates[key]||''"
        )


update_graph(home)

(OUT / 'index.html').write_text(
    str(home),
    encoding='utf-8'
)


# UPDATE MUSIC CATALOGUE PAGE

music = B(
    (OUT / 'music/index.html').read_text(
        encoding='utf-8'
    ),
    'html.parser'
)

grid = music.select_one('.grid')
grid.clear()

for r in rows:
    grid.append(
        B(card(r), 'html.parser').article
    )

update_graph(music)

(OUT / 'music/index.html').write_text(
    str(music),
    encoding='utf-8'
)


# GENERATE INDIVIDUAL RELEASE PAGES

style = music.style.text

for r in rows:

    folder = OUT / 'music' / r['id']
    folder.mkdir(parents=True, exist_ok=True)

    url = BASE + '/music/' + r['id'] + '/'
    title = esc(r['title'] + ' — vrshan')

    description = esc(
        'Explore ' + r['title']
        + ' by vrshan, independent music artist from India.',
        quote=True
    )

    structured_data = js(
        dict(
            schema(r),
            **{'@context': 'https://schema.org'}
        )
    )

    page = f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<meta name="description" content="{description}">
<link rel="canonical" href="{url}">
<link rel="icon" href="/favicon.svg">
<style>{style}</style>
<script type="application/ld+json">{structured_data}</script>
</head>
<body>
<nav>
<a href="/">vrshan</a>
<a href="/music/">All music</a>
<a href="/about/">About</a>
</nav>
<h1>{title}</h1>
{card(r)}
<footer>
<a href="/music/">Explore the full catalogue</a>
</footer>
</body>
</html>'''

    (folder / 'index.html').write_text(
        page,
        encoding='utf-8'
    )


# AUTOMATIC GOOGLE SITEMAP AND IMAGE SITEMAP

ns = 'http://www.sitemaps.org/schemas/sitemap/0.9'
im = 'http://www.google.com/schemas/sitemap-image/1.1'

ET.register_namespace('', ns)
ET.register_namespace('image', im)

tree = ET.parse(OUT / 'sitemap.xml')
rt = tree.getroot()

existing_urls = {
    u.findtext('{' + ns + '}loc'): u
    for u in rt.findall('{' + ns + '}url')
}

for r in rows:

    page_url = BASE + '/music/' + r['id'] + '/'

    if page_url in existing_urls:
        u = existing_urls[page_url]
    else:
        u = ET.SubElement(rt, '{' + ns + '}url')

        ET.SubElement(
            u, '{' + ns + '}loc'
        ).text = page_url

        existing_urls[page_url] = u

    if r['cover']:

        image_url = (
            BASE + r['cover']
            if r['cover'].startswith('/')
            else r['cover']
        )

        existing_images = {
            img.findtext('{' + im + '}loc')
            for img in u.findall('{' + im + '}image')
        }

        if image_url not in existing_images:

            image = ET.SubElement(
                u, '{' + im + '}image'
            )

            ET.SubElement(
                image, '{' + im + '}loc'
            ).text = image_url


tree.write(
    OUT / 'sitemap.xml',
    encoding='utf-8',
    xml_declaration=True
)

# PRIVACY-FIRST GOOGLE ANALYTICS (all generated HTML pages)

GA_ID = 'G-NN018HH22M'
GA_SCRIPT = """(function () {
  const key = 'vrshan_analytics_consent_v1';
  let started = false;
  function preference() { try { return localStorage.getItem(key); } catch (_) { return null; } }
  function start() {
    if (started) return;
    started = true;
    window.dataLayer = window.dataLayer || [];
    window.gtag = function () { window.dataLayer.push(arguments); };
    gtag('consent', 'default', {analytics_storage:'granted', ad_storage:'denied', ad_user_data:'denied', ad_personalization:'denied'});
    gtag('js', new Date());
    gtag('config', 'G-NN018HH22M', {allow_google_signals:false, allow_ad_personalization_signals:false});
    const tag = document.createElement('script');
    tag.async = true;
    tag.src = 'https://www.googletagmanager.com/gtag/js?id=G-NN018HH22M';
    document.head.appendChild(tag);
  }
  if (preference() === 'yes') start();
  function ui() {
    const box = document.createElement('aside');
    box.setAttribute('aria-label', 'Analytics privacy preferences');
    box.style.cssText = 'position:fixed;bottom:18px;left:18px;max-width:min(340px,calc(100vw - 36px));z-index:2147483647;background:#101827;color:#fff;padding:16px;border:1px solid #527aff;border-radius:10px;font:14px/1.5 system-ui;box-sizing:border-box;box-shadow:0 4px 24px #0008';
    const settings = document.createElement('button');
    settings.textContent = 'Privacy settings';
    settings.style.cssText = 'position:fixed;bottom:4px;left:8px;z-index:2147483646;background:#101827;color:#fff;border:1px solid #527aff;border-radius:4px;padding:4px 8px;font:12px system-ui;cursor:pointer';
    const message = document.createElement('p');
    message.textContent = 'Allow optional Google Analytics cookies to help understand website visits and music link clicks? Google processes usage data. You can decline or change your choice anytime.';
    message.style.margin = '0 0 12px';
    box.appendChild(message);
    function choose(value) {
      try { localStorage.setItem(key, value); } catch (_) {}
      if (value === 'yes') start();
      else if (started) {
        window['ga-disable-G-NN018HH22M'] = true;
        gtag('consent','update',{analytics_storage:'denied'});
        document.cookie.split(';').forEach(function(c) {
          const name = c.split('=')[0].trim();
          if (/^_ga(?:_|$)/.test(name)) {
            ['', ';domain=' + location.hostname, ';domain=.' + location.hostname].forEach(function(domain) {
              document.cookie = name + '=;Max-Age=0;path=/' + domain;
            });
          }
        });
        location.reload();
      }
      box.hidden = true;
    }
    [['Accept analytics','yes'],['Decline','no']].forEach(function(pair) {
      const button = document.createElement('button');
      button.textContent = pair[0];
      button.style.cssText = 'background:#172746;color:white;border:1px solid #7895ff;border-radius:5px;padding:8px 10px;margin-right:8px;font:inherit;cursor:pointer';
      button.onclick = function() { choose(pair[1]); };
      box.appendChild(button);
    });
    settings.onclick = function() { box.hidden = !box.hidden; };
    box.hidden = preference() !== null;
    document.body.appendChild(settings);
    document.body.appendChild(box);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ui);
  else ui();
})();"""


def install_analytics(output):
    count = 0
    for path in output.rglob('*.html'):
        source = path.read_text(encoding='utf-8')
        if 'id="vrshan-analytics"' in source:
            continue
        if re.search(r'googletagmanager\.com/(?:gtag/js|gtm\.js)|G-NN018HH22M', source, re.I):
            raise RuntimeError(f'Existing analytics tag found; check for duplicates: {path}')
        tag = '<script id="vrshan-analytics">' + GA_SCRIPT + '</script>'
        source, inserted = re.subn(r'<head(?:\s[^>]*)?>', lambda m: m.group(0) + '\n' + tag, source, count=1, flags=re.I)
        if not inserted:
            raise RuntimeError(f'No HTML head found: {path}')
        path.write_text(source, encoding='utf-8')
        count += 1
    print(f'Google Analytics consent controls installed on {count} HTML pages.')


install_analytics(OUT)

print('----------------------------------------')
print('VRSHAN WEBSITE BUILD SUCCESSFUL')
print(f'Total releases: {len(rows)}')
print('Discography updated')
print('Radio updated')
print('Release pages generated')
print('SEO structured data updated')
print('Google sitemap updated')
print('----------------------------------------')
