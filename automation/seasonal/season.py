"""Exact named season matching; native season thumbnails only."""
from quality import norm

def season_match(h,m,tm):
    tid=m.get('themoviedb_id')
    if h.get('type')!='TV' or not tid or str(h.get('mal_id'))!=str(m.get('mal_id')):return None
    try:d=tm(f'tv/{tid}',append_to_response='external_ids,alternative_titles')
    except Exception:return None
    if str(d.get('id'))!=str(tid) or 16 not in {g.get('id') for g in d.get('genres',[])}:return None
    names={norm(x) for x in [h.get('title'),h.get('title_english'),h.get('title_japanese'),*[t.get('title') for t in h.get('titles',[]) if isinstance(t,dict)]] if x}
    parents={norm(x) for x in [d.get('name'),d.get('original_name'),*[t.get('title') for t in (d.get('alternative_titles') or {}).get('results',[])]] if x}
    year=str((h.get('aired') or {}).get('from') or '')[:4]
    hits=[]
    for s in d.get('seasons',[]):
        sn=s.get('season_number'); name=norm(s.get('name')); sy=str(s.get('air_date') or '')[:4]
        if not sn or not name or year!=sy:continue
        if name in names or any(p+name in names for p in parents):hits.append(s)
    if len(hits)!=1:return None
    return tid,hits[0]['season_number'],hits[0]['name']

def season_card(art,match):
    # TMDB and TVDB season numbers are not interchangeable. Only accept artwork
    # attached to the matched TMDB season itself, never generic show artwork.
    from PIL import ImageOps
    from artwork import REJECTED_HASHES
    tid,sn,name=match
    try:g=art.tm(f'tv/{tid}/season/{sn}/images',include_image_language='en,ja')
    except Exception:return []
    for r in art.ranked(g.get('backdrops',[])+g.get('posters',[])):
        if r.get('iso_639_1') not in ('en','ja') or not r.get('file_path'):continue
        url='https://image.tmdb.org/t/p/original'+r['file_path']
        if url in art.used:continue
        im=art.image(url)
        if im is None:continue
        gray=ImageOps.fit(im.convert('L'),(17,16));pix=list(gray.getdata());sig=0
        for y in range(16):
            for x in range(16):sig=(sig<<1)|int(pix[y*17+x]>pix[y*17+x+1])
        if any((sig^old).bit_count()<=12 for old in art.hashes+REJECTED_HASHES):continue
        art.hashes.append(sig);art.used.add(url)
        return [(im,dict(image=url,artwork_provider='TMDB',artwork_type='native landscape season artwork',image_language=r['iso_639_1'],width=im.width,height=im.height,visual_hash=format(sig,'064x'),season_number=sn,season_name=name))]
    return []
