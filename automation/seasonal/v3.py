"""Nuvio V3 backdrop-only generator. V2 inputs and V11 renderer are read-only.

Only actual catalog titles are eligible. Outputs are drafts for human review.
Credentials are prompted locally, never written to a file or included in logs.
"""
import argparse
import getpass
import json
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageOps

from generate import render
from artwork import Art, load_rejections
from quality import verify_mapping, recover_movie, filter_cards
from season import season_match, season_card

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'v3-output'
BASE = 'https://api.tenrai.org/v1'
PILOTS = ('anime-archive/2011', 'curated/modern-classics', 'themes/cyberpunk')


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')


def jobs():
    catalogs = {(c['id'], c['type']): c for c in read_json(ROOT/'AIOMetadata-V2-Final.json')['catalogs']}
    result = {}
    for collection in read_json(ROOT/'Nuvio-Collections-V2-Final.json'):
        for folder in collection['folders']:
            url = folder['heroBackdropUrl']
            prefix = 'https://raw.githubusercontent.com/inekopark/nuvio-anime-artwork/main/'
            if not (url.startswith(prefix) and url.endswith('.jpg')):
                continue
            relative = url[len(prefix):]
            group, slug = ('anime-archive', Path(relative).stem) if relative.startswith('backdrops/') else (relative.split('/')[0], Path(relative).stem)
            if group not in ('curated', 'themes', 'anime-discover', 'anime-archive'):
                raise ValueError('Unexpected backdrop group: ' + group)
            sources = [catalogs[(s['catalogId'], s['type'])] for s in folder['sources']]
            key = group+'/'+slug
            result[key] = dict(group=group, slug=slug, title=folder['title'], folder_id=folder['id'], old_url=url,
                               new_path=f'v3/{group}/backdrops/{slug}.webp', sources=sources)
    if len(result) != 50:
        raise ValueError(f'Expected exactly 50 V2 JPG backdrop jobs, got {len(result)}')
    return result


class Providers:
    def __init__(self, token, fanart, mdb):
        self.s = requests.Session()
        self.token, self.fanart, self.mdb = token, fanart, mdb

    def get(self, url, headers=None, **params):
        for attempt in range(3):
            try:
                r = self.s.get(url, headers=headers, params=params, timeout=30)
                if r.status_code == 429:
                    delay = int(r.headers.get('Retry-After', '8'))
                    if delay > 60:
                        raise RuntimeError('Provider rate limit; wait before retrying')
                    time.sleep(max(2, delay)); continue
                if r.status_code in (401,403):
                    raise RuntimeError(f'Provider authorization rejected ({r.status_code})')
                r.raise_for_status(); return r.json()
            except (requests.RequestException, ValueError):
                if attempt == 2:
                    raise RuntimeError('Provider request failed: '+url.split('?')[0]) from None
                time.sleep(2**attempt)
        raise RuntimeError('Provider rate limited: '+url.split('?')[0])

    def tm(self, path, **params):
        return self.get('https://api.themoviedb.org/3/'+path, headers={'Authorization':'Bearer '+self.token}, **params)

    def tenrai(self, path, **params):
        time.sleep(.35)
        return self.get(BASE+'/'+path, **params)

    def art(self):
        return Art(self.s, self.tm, self.fanart)


def tmdb_candidates(provider, source):
    disc = source['metadata']['discover']
    kind = disc['mediaType']
    params = dict(disc['params'])
    for page in range(1, 6):
        data = provider.tm('discover/'+kind, **params, page=page)
        for row in data.get('results', []):
            yield kind, row
        if page >= data.get('total_pages', 1): break


def mal_candidates(provider, source):
    cid = source['id']; params = {'sfw':'true'}
    if cid.endswith('.seasonalarchive'):
        p = source['metadata']['discover']['params']
        path = f"seasons/{p['seasonYear']}/{p['season'].lower()}"
        params.update(order_by='members', sort='desc')
    elif cid == 'mal.airing':
        path = 'top/anime'; params['filter'] = 'airing'
    elif cid == 'mal.upcoming':
        path = 'top/anime'; params['filter'] = 'upcoming'
    elif cid == 'mal.most_popular':
        path = 'top/anime'; params['filter'] = 'bypopularity'
    elif cid == 'mal.top_anime':
        path = 'top/anime'
    elif cid == 'mal.top_movies':
        path = 'top/anime'; params['type'] = 'movie'
    else:
        raise ValueError('Unexpected MAL catalog '+cid)
    for page in range(1, 5 if not cid.endswith('.seasonalarchive') else 3):
        data = provider.tenrai(path, **params, page=page)
        yield from data.get('data', [])
        if not data.get('pagination', {}).get('has_next_page'): break


def interleave(iterables):
    active = [iter(x) for x in iterables]
    while active:
        keep = []
        for it in active:
            try: yield next(it); keep.append(it)
            except StopIteration: pass
        active = keep


def mdb_candidates(provider, source):
    lid = source['id'].split('.')[-1]; kind = 'tv' if source['type']=='series' else 'movie'
    public_url = source['metadata']['url'].rstrip('/')+'/json'
    for offset in ((0, 100) if provider.mdb else (0,)):
        if provider.mdb:
            data = provider.get(f'https://api.mdblist.com/lists/{lid}/items', apikey=provider.mdb, limit=100, offset=offset)
        else:
            try: data = provider.get(public_url)
            except RuntimeError: raise RuntimeError('Public MDBList feed unavailable; retry with --mdblist-auth') from None
        if isinstance(data, list): rows = data
        elif isinstance(data, dict):
            rows = data.get('shows' if kind=='tv' else 'movies', data.get('items', []))
        else: rows = []
        if not isinstance(rows, list): raise RuntimeError('Unrecognized MDBList items response')
        for row in rows[:200]:
            if not isinstance(row, dict): continue
            expected = 'show' if kind=='tv' else 'movie'
            if row.get('mediatype') not in (None,expected): continue
            if row.get('adult'): continue
            ids = row.get('ids') or {}
            tid = row.get('tmdb_id') or ids.get('tmdb') or row.get('id')
            iid = row.get('imdb_id') or ids.get('imdb')
            if tid:
                yield kind, {'id':tid}
            elif iid:
                hit = resolve_external(provider, str(iid), kind)
                if hit: yield hit
        if len(rows) < 100: break


def resolve_external(provider, ident, kind='tv'):
    if ident.startswith('tmdb:'):
        tail = ident.split(':')[-1]
        if tail.isdigit(): return kind, {'id':int(tail)}
    if ident.startswith('tt'):
        source, value = 'imdb_id', ident
    elif ident.startswith('tvdb:'):
        source, value = 'tvdb_id', ident.split(':', 1)[1]
    else: return None
    data = provider.tm('find/'+value, external_source=source)
    rows = data.get('tv_results' if kind=='tv' else 'movie_results', [])
    return (kind, rows[0]) if len(rows) == 1 else None


def anicat_candidates(provider, source):
    url = source['sourceUrl']
    seen = set()
    for skip in (0, 100):
        link = url if not skip else url.removesuffix('.json')+f'/skip={skip}.json'
        data = provider.get(link)
        rows = data.get('metas', [])
        if not rows: break
        for row in rows:
            ident = row.get('id','')
            if not ident or ident in seen: continue
            seen.add(ident)
            if ident.startswith('anilist:'):
                mapping = provider.get('https://api.ani.zip/mappings', anilist_id=ident.split(':')[-1]).get('mappings', {})
                mid = mapping.get('mal_id')
                if mid:
                    h = provider.tenrai('anime/'+str(mid)).get('data', {})
                    if str(h.get('mal_id')) == str(mid): yield 'mal', h
            else:
                hit = resolve_external(provider, ident, 'tv')
                if hit: yield hit


def anime_card(provider, art, row, seen):
    mid = row.get('mal_id')
    if not mid or ('mal', mid) in seen: return None
    seen.add(('mal', mid))
    if row.get('adult') or str(row.get('rating','')).startswith('Rx'): return None
    genres = {str(x.get('name','')).lower() for key in ('genres','explicit_genres','themes') for x in row.get(key,[]) if isinstance(x,dict)}
    if genres & {'hentai','erotica'}: return None
    title = row.get('title_english') or row.get('title') or str(mid)
    z = provider.get('https://api.ani.zip/mappings', mal_id=mid)
    m = z.get('mappings', {}) or {}
    if str(m.get('mal_id')) != str(mid): m = {'mal_id':mid}
    verified = verify_mapping(row,m,provider.tm) or recover_movie(row,m,provider.tm)
    mapped = (verified[0],str(verified[1])) if verified else None
    if not verified or mapped in seen:
        sm = season_match(row,m,provider.tm)
        if not sm or ('season',str(sm[0]),sm[1]) in seen: return None
        options = season_card(art,sm)
        if not options: return None
        seen.add(('season',str(sm[0]),sm[1]))
    else:
        kind,tid,tvdb,imdb = verified
        options = art.select(kind,tid,tvdb,imdb,max_images=1)
        if not options: return None
        seen.add(mapped)
    im,rec = options[0]
    return im,dict(rec,title=title,mal_id=mid,production_key=f'mal:{mid}',members=row.get('members',0),favorites=row.get('favorites',0),score=row.get('score',0),aired=(row.get('aired') or {}).get('from'),mappings=m)


def regular_card(provider, art, kind, row, seen):
    tid = row.get('id')
    key = kind,str(tid)
    if not tid or key in seen: return None
    seen.add(key)
    d = provider.tm(f'{kind}/{tid}', append_to_response='external_ids')
    if str(d.get('id')) != str(tid) or d.get('adult'): return None
    ext = d.get('external_ids') or {}
    opts = art.select(kind,tid,ext.get('tvdb_id'),ext.get('imdb_id'),max_images=1)
    if not opts: return None
    im,rec = opts[0]
    return im,dict(rec,title=d.get('title') or d.get('name') or str(tid),tmdb_id=tid,type=kind,production_key=f'tmdb:{kind}:{tid}',tmdb_collection=(d.get('belongs_to_collection') or {}).get('id'),popularity=d.get('popularity',0),vote_count=d.get('vote_count',0),vote_average=d.get('vote_average',0),date=d.get('release_date') or d.get('first_air_date'))


def candidates(provider, source):
    if source['source'] == 'tmdb': yield from tmdb_candidates(provider,source)
    elif source['source'] == 'mal':
        for row in mal_candidates(provider,source): yield 'mal',row
    elif source['source'] == 'mdblist': yield from mdb_candidates(provider,source)
    elif source['source'] == 'custom': yield from anicat_candidates(provider,source)
    else: raise ValueError('Unsupported source '+source['source'])


def sheet(images, records, path):
    count=len(images); im=Image.new('RGB',(1200,((count+3)//4)*196),'#17191c'); draw=ImageDraw.Draw(im)
    for i,card in enumerate(images):
        x=(i%4)*300; y=(i//4)*196
        im.paste(ImageOps.fit(card,(294,165)),(x,y))
        label=(f'{i+1}. '+str(records[i]['title'])[:36]).encode('ascii','replace').decode()
        draw.text((x+3,y+168),label,fill='white')
    path.parent.mkdir(parents=True,exist_ok=True); im.save(path,quality=90)


def build(job, provider, out, reuse=False):
    name=job['group']+'/'+job['slug']; cache=out/'cards'/job['group']/job['slug']
    # Reload the original V11 rejections each job. A wrong-year image may be
    # correct for a different archive year; never blacklist those globally.
    import artwork
    artwork.load_rejections(ROOT/'rejected-artwork.json')
    extra=read_json(ROOT/'v3-rejections.json') if (ROOT/'v3-rejections.json').exists() else {}
    for block in (extra.get('global',{}),extra.get('jobs',{}).get(name,{})):
        artwork.REJECTED_URLS.update(block.get('urls',[]));artwork.REJECTED_HASHES.extend(int(h,16) for h in block.get('hashes',[]))
    if reuse:
        records=read_json(cache/'manifest.json'); images=[Image.open(cache/f'{i+1:03}.webp').convert('RGB') for i in range(len(records))]
        from artwork import REJECTED_URLS, REJECTED_HASHES
        keep=[i for i,r in enumerate(records) if r.get('image') not in REJECTED_URLS and not any((int(r.get('visual_hash','0'),16)^h).bit_count()<=12 for h in REJECTED_HASHES)]
        images,records=[images[i] for i in keep],[records[i] for i in keep]
    else:
        art=provider.art(); seen=set(); images=[]; records=[]
        for kind,row in interleave(candidates(provider,s) for s in job['sources']):
            if len(images)>=42: break
            try: item=anime_card(provider,art,row,seen) if kind=='mal' else regular_card(provider,art,kind,row,seen)
            except RuntimeError as e:
                print('SKIP candidate:',str(e)); continue
            if not item: continue
            im,rec=item; images.append(im);records.append(rec);print(name,len(images),rec['title'],flush=True)
        cache.mkdir(parents=True,exist_ok=True)
        for i,im in enumerate(images): im.save(cache/f'{i+1:03}.webp',lossless=True)
        write_json(cache/'manifest.json',records)
    images,records,dropped=filter_cards(images,records,job['slug'])
    audit=out/'audit'/job['group']/job['slug']; write_json(audit/'dropped.json',dropped)
    if len(images)<12: raise RuntimeError(f'Only {len(images)} verified cards; need at least 12; no backdrop generated')
    dest=out/job['new_path'];dest.parent.mkdir(parents=True,exist_ok=True)
    placement=[];render(images,records=records,slug=job['slug'],placement=placement).save(dest,format='WEBP',quality=94,method=4)
    write_json(audit/'sources.json',records);write_json(audit/'placement.json',placement)
    sheet(images,records,out/'review'/job['group']/(job['slug']+'.jpg'))
    print('DRAFT:',dest,'cards:',len(records),'placed:',len(placement),flush=True)


def main():
    p=argparse.ArgumentParser(); group=p.add_mutually_exclusive_group();group.add_argument('--all',action='store_true');group.add_argument('--only',nargs='+');group.add_argument('--list',action='store_true');p.add_argument('--reuse',action='store_true');p.add_argument('--resume',action='store_true',help='Skip already completed outputs');p.add_argument('--refresh',nargs='+',default=[],help='With --resume, force these targets to regenerate');p.add_argument('--mdblist-auth',action='store_true',help='Optional local API credential if public MDBList feeds fail');p.add_argument('--output',type=Path,default=OUT)
    args=p.parse_args(); all_jobs=jobs()
    if args.list:
        for key,j in all_jobs.items(): print(key,'|',j['title'],'|',', '.join(s['id'] for s in j['sources']))
        return
    keys=list(all_jobs) if args.all else (args.only or list(PILOTS))
    if any(k not in all_jobs for k in keys): p.error('Unknown target; use --list')
    if any(k not in keys for k in args.refresh): p.error('--refresh targets must be in the selected jobs')
    if args.refresh and not args.resume: p.error('--refresh requires --resume')
    skipped=[]
    if args.resume:
        summary=args.output/'run-summary.json'
        previous_failed=set(read_json(summary).get('failed',[])) if summary.is_file() else set()
        def complete(k):
            j=all_jobs[k]; a=args.output/'audit'/j['group']/j['slug']
            return (k not in previous_failed and (args.output/j['new_path']).is_file() and (a/'sources.json').is_file() and (a/'placement.json').is_file() and (args.output/'review'/j['group']/(j['slug']+'.jpg')).is_file())
        skipped=[k for k in keys if k not in args.refresh and complete(k)]
        keys=[k for k in keys if k not in skipped]
        for k in skipped: print('KEEP existing:',k)
    if not keys: print('All selected outputs already complete.');return
    provider=None
    if not args.reuse:
        token=getpass.getpass('TMDB read access token (local only): ').strip()
        fanart=getpass.getpass('Fanart.tv project key (local only): ').strip()
        mdb=getpass.getpass('MDBList API key (local only): ').strip() if args.mdblist_auth else ''
        if not token or not fanart: p.error('TMDB and Fanart.tv credentials are required for fresh retrieval')
        provider=Providers(token,fanart,mdb)
    load_rejections(ROOT/'rejected-artwork.json'); failures=[]
    for key in keys:
        try: build(all_jobs[key],provider,args.output,args.reuse)
        except Exception as e:
            print('FAILED',key,type(e).__name__,str(e).split('?')[0],flush=True);failures.append(key)
    write_json(args.output/'run-summary.json',{'requested':keys,'kept_existing':skipped,'failed':failures,'draft_only':True})
    print('Review all unshaded cards and actual backdrop on TV before publishing.')
    if failures: raise SystemExit(1)


if __name__ == '__main__': main()
