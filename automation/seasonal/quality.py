"""Conservative identity and composition checks; human review still required."""
import unicodedata
from collections import Counter
import numpy as np
from PIL import ImageOps, ImageFilter
BAD_COMIX={1004,6281,8297}
def titlekey(m):
    return str(m.get('production_key') or m.get('mal_id') or m.get('tmdb_id') or m.get('title') or m.get('file'))
def norm(s):
    return ''.join(c for c in unicodedata.normalize('NFKD',str(s or '')).casefold() if c.isalnum())
def verify_mapping(h,m,tm):
    tid=m.get('themoviedb_id'); mid=h.get('mal_id')
    if not tid or str(m.get('mal_id'))!=str(mid):return None
    names={norm(t) for t in [h.get('title'),h.get('title_english'),h.get('title_japanese'),*[t.get('title') for t in h.get('titles',[]) if isinstance(t,dict)]] if t}
    year=str((h.get('aired') or {}).get('from') or '')[:4]
    kinds=['movie'] if h.get('type')=='Movie' else ['tv'] if h.get('type')=='TV' else ['movie','tv']
    for kind in kinds:
        try:
            d=tm(f'{kind}/{tid}',append_to_response='external_ids,alternative_titles')
            if str(d.get('id'))!=str(tid):continue
            alt=d.get('alternative_titles') or {}
            dn={norm(t) for t in [d.get('title'),d.get('name'),d.get('original_title'),d.get('original_name'),*[t.get('title') for t in alt.get('titles',alt.get('results',[])) if isinstance(t,dict)]] if t}
            dy=str(d.get('release_date') or d.get('first_air_date') or '')[:4]
            if not names & dn or not year.isdigit() or not dy.isdigit() or abs(int(year)-int(dy))>1:continue
            if 16 not in {g.get('id') for g in d.get('genres',[]) if isinstance(g,dict)}:continue
            ext=d.get('external_ids') or {}; tvdb=ext.get('tvdb_id'); imdb=ext.get('imdb_id') or d.get('imdb_id')
            if m.get('imdb_id') and imdb and m['imdb_id']!=imdb:continue
            if kind=='tv' and str(tvdb)!=str(m.get('thetvdb_id')):tvdb=None
            return kind,tid,tvdb,imdb
        except Exception:continue
    return None

def signature(im):
    a=np.asarray(ImageOps.fit(im.convert('RGB'),(48,27)).filter(ImageFilter.GaussianBlur(1.5)),dtype=np.float32)/255
    return a[2:-2,2:-2]
def similar(a,b):
    mae=float(np.abs(a-b).mean())
    ga=a.mean(2).ravel();gb=b.mean(2).ravel();ga-=ga.mean();gb-=gb.mean()
    corr=float(np.dot(ga,gb)/max(1e-8,np.linalg.norm(ga)*np.linalg.norm(gb)))
    return mae<.065 or (mae<.15 and corr>.93)
def filter_cards(images,records,slug,legacy=False):
    counts=Counter(); out=[]; meta=[]; sigs=[]; dropped=[]
    seen=Counter(); indexed=[]
    for i,r in enumerate(records):
        k=titlekey(r); indexed.append((seen[k],i));seen[k]+=1
    for _,i in sorted(indexed):
        r=records[i]; k=titlekey(r); reason=None
        if 'season poster landscape composition' in r.get('artwork_type',''):reason='padded portrait fallback'
        elif legacy and slug=='comix-wave-films' and r.get('mal_id') in BAD_COMIX:reason='known suspect V8 artwork mapping'
        elif counts[k]>=2:reason='maximum two artworks per production'
        else:
            sig=signature(images[i])
            if any(similar(sig,s) for s in sigs):reason='near-identical composition'
        if reason:dropped.append(dict(card=i+1,title=r.get('title'),reason=reason));continue
        counts[k]+=1;out.append(images[i]);meta.append(r);sigs.append(sig)
    return out,meta,dropped

def recover_movie(h,m,tm):
    """Search alternate titles, requiring exact normalized alias, year and animation."""
    if h.get('type')!='Movie':return None
    names=list(dict.fromkeys(t for t in [h.get('title_english'),h.get('title'),h.get('title_japanese'),*[t.get('title') for t in h.get('titles',[]) if isinstance(t,dict)]] if t))
    year=str((h.get('aired') or {}).get('from') or '')[:4]
    if not year.isdigit():return None
    keys={norm(t) for t in names}; candidates=set()
    for name in names[:4]:
        try:
            for r in tm('search/movie',query=name,include_adult='false',year=year).get('results',[]):
                if r.get('id') and 16 in r.get('genre_ids',[]) and keys & {norm(r.get('title')),norm(r.get('original_title'))}:candidates.add(r['id'])
        except Exception:continue
    hits=[]
    for tid in sorted(candidates):
        corrected=dict(m,themoviedb_id=tid,mal_id=h.get('mal_id'))
        v=verify_mapping(h,corrected,tm)
        if v:hits.append(v)
    return hits[0] if len(hits)==1 else None
