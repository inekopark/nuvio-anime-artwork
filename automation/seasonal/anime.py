"""Anime-first pilot retrieval. No credentials sent to artwork hosts."""
import time, io, re
from datetime import date
from PIL import Image
import requests

def norm(s): return ''.join(c.lower() for c in (s or '') if c.isalnum())

def retrieve(session, slug, studio_id, tm, blocked, curated, fanart_key='', allow_tmdb=True):
    def get(url, **params):
        for attempt in range(2):
            try:
                r=session.get(url,params=params,timeout=20)
                if r.status_code==429:
                    time.sleep(min(60,max(2,int(r.headers.get('Retry-After','5')))));continue
                r.raise_for_status();return r.json()
            except (requests.RequestException,ValueError) as e:
                if attempt: print('Provider unavailable:',url.split('?')[0],type(e).__name__)
                else:time.sleep(1)
        return {}
    def gql(query, variables):
        try:
            r=session.post('https://graphql.anilist.co',json={'query':query,'variables':variables},timeout=20);r.raise_for_status();return r.json().get('data',{}) or {}
        except (requests.RequestException,ValueError):return {}
    from artwork import Art
    from quality import verify_mapping, recover_movie
    from season import season_match, season_card
    art=Art(session,tm,fanart_key)
    rows=[]
    for page in range(1,21):
        data=get('https://api.tenrai.org/v1/anime',producers=studio_id,page=page)
        rows.extend(data.get('data',[]) or [])
        if not data.get('pagination',{}).get('has_next_page'):break
        time.sleep(1)
    if not rows:
        raise RuntimeError('Tenrai filmography unavailable; retry later or use --local. No silent TMDB studio substitution.')
    def titles(h):
        return [str(t) for t in [h.get('title'),h.get('title_english'),h.get('title_japanese'),*[t.get('title') for t in h.get('titles',[]) if isinstance(t,dict)]] if t]
    def eligible(h):
        names=titles(h); studioids={str(t.get('mal_id')) for t in h.get('studios',[]) if isinstance(t,dict)}
        if str(studio_id) not in studioids:return False
        if h.get('rating','') and str(h['rating']).startswith('Rx'):return False
        genres={str(t.get('name','')).lower() for k in ('genres','explicit_genres','themes') for t in h.get(k,[]) if isinstance(t,dict)}
        if genres & {'hentai','erotica'}:return False
        if h.get('adult') or h.get('is_adult'):return False
        released=(h.get('aired') or {}).get('from') or ''
        return bool(released and released[:10]<=date.today().isoformat())
    rows=sorted((h for h in rows if eligible(h)),key=lambda h:h.get('members') or 0,reverse=True)
    print(slug,'Tenrai verified studio titles:',len(rows))
    images=[]; manifest=[]; seen=set(); mapped=set(); accepted=[]; shared=[]
    for h in rows:
        if len(images)>=49:break
        mid=h.get('mal_id'); names=titles(h); title=h.get('title_english') or h.get('title') or str(mid)
        if not mid:continue
        z=get('https://api.ani.zip/mappings',mal_id=mid); time.sleep(.45)
        m=z.get('mappings',{}) or {}
        if str(m.get('mal_id'))!=str(mid):m={'mal_id':mid}
        verified=verify_mapping(h,m,tm)
        if not verified and allow_tmdb:
            verified=recover_movie(h,m,tm)
            if verified:
                m=dict(mal_id=mid,themoviedb_id=verified[1],imdb_id=verified[3]); print(slug,"recovered movie mapping:",title,verified[1])
        if not verified or (verified[0]=="tv" and ("tv",str(verified[1] or verified[2] or mid)) in mapped):
            match=season_match(h,m,tm) if allow_tmdb else None
            if match:
                key=('season',str(match[0]),match[1])
                options=[]
                if key not in mapped:
                    options=season_card(art,match)
                    for im,record in options:
                        mapped.add(key);images.append(im);manifest.append(dict(record,title=title,mal_id=mid,studio_mal_id=studio_id,metadata_provider='Tenrai',mappings=m,members=h.get('members',0),favorites=h.get('favorites',0),score=h.get('score',0)))
                        print(slug,len(images),title,'verified season',match[1])
                    if options:continue
            print(slug,'SKIP unverified artwork mapping or no suitable season art:',title);continue
        kind,tid,tvdb,imdb=verified
        # Avoid unverified AniZip image URLs; use validated IDs instead.
        z={}
        key=(kind,str(tid or tvdb or mid))
        if key in mapped:
            # Shared show IDs cannot establish season-specific artwork. Record the
            # additional MAL installment, but do not relabel a generic show card.
            shared.append({'mal_id':mid,'title':title,'shared_mapping':key})
            continue
        # The explicit MAL mapping establishes identity; season-level matches still need review.
        options=art.select(kind,tid,tvdb,None,z,allow_tmdb,max_images=1)
        if options:
            mapped.add(key); accepted.append((kind,tid,tvdb,m,z,title,mid,h))
        for im,record in options:
            if len(images)>=49:break
            images.append(im);manifest.append(dict(record,title=title,mal_id=mid,studio_mal_id=studio_id,metadata_provider='Tenrai',mappings=m,members=h.get('members',0),favorites=h.get('favorites',0),score=h.get('score',0)))
            print(slug,len(images),title,record['artwork_provider'],record['artwork_type'])
    # Exhaust distinct productions first; then round-robin alternate artwork.
    if len(images)<28:
        for _ in range(1):
            for kind,tid,tvdb,m,z,title,mid,h in accepted:
                if len(images)>=28:break
                for im,record in art.select(kind,tid,tvdb,None,z,allow_tmdb,max_images=1):
                    images.append(im);manifest.append(dict(record,title=title,mal_id=mid,studio_mal_id=studio_id,metadata_provider='Tenrai',mappings=m,members=h.get('members',0),favorites=h.get('favorites',0),score=h.get('score',0)))
                    print(slug,len(images),title,'alternate',record['artwork_provider'],record['artwork_type'])
            if len(images)>=28:break
    for r in manifest:
        k=(('movie' if any(a[6]==r['mal_id'] and a[0]=='movie' for a in accepted) else 'tv'),str(r['mappings'].get('themoviedb_id') or r['mappings'].get('thetvdb_id') or r['mal_id']))
        r['related_shared_mapping']=[v for v in shared if tuple(v['shared_mapping'])==k]
    return images,manifest
