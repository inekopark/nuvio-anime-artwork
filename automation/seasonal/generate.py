import argparse, getpass, io, time, random, json
from datetime import date
from pathlib import Path
import requests
import numpy as np
import cv2
from PIL import Image, ImageOps, ImageDraw
from anime import retrieve
ROOT=Path(__file__).resolve().parent
STUDIOS=json.loads((ROOT/'studios.json').read_text())
TARGETS=['a-1-pictures', 'mappa', 'shaft', 'sunrise', 'white-fox', 'trigger', 'comix-wave-films']
def render(images, seed=42, titles=None, records=None, slug="", placement=None):
    images=list(images)
    records=records if records is not None else [{'title':t} for t in (titles or [str(i) for i in range(len(images))])]
    W,H=3840,2160; canvas=Image.new('RGB',(4800,2880),'#090b0e')
    # Choose a near-square grid; never recycle the same image to fill a slot.
    n=len(images)
    rows,cols=max(((r,c) for r in range(2,8) for c in range(2,8) if r*c<=n and .70<=r/(c-.5)<=1.35),key=lambda rc:(rc[0]*rc[1],-abs(rc[0]/(rc[1]-.5)-1)))
    step_x=4800/(cols-.5); step_y=2880/rows
    gap=max(10,round(step_x*.018));tw=round(step_x)-gap;th=round(step_y)-gap
    mask=Image.new('L',(tw,th)); ImageDraw.Draw(mask).rounded_rectangle((0,0,tw-1,th-1),radius=round(tw*.022),fill=255)
    src=np.float32([[0,0],[4800,0],[4800,2880],[0,2880]])
    dst=np.float32([[-700,200],[4000,-520],[4400,2740],[220,2020]])
    matrix=cv2.getPerspectiveTransform(src,dst)
    from placement import assign
    slots=assign(records,slug,rows,cols,step_x,step_y,tw,th,matrix)
    for slot in slots:
        im=ImageOps.fit(images[slot['card']-1].convert('RGB'),(tw,th),Image.Resampling.LANCZOS)
        canvas.paste(im,tuple(slot['origin']),mask)
    if placement is not None:placement.extend(slots)
    arr=cv2.warpPerspective(np.asarray(canvas),cv2.getPerspectiveTransform(src,dst),(W,H),flags=cv2.INTER_CUBIC,borderValue=(9,11,14))
    del canvas
    x=np.arange(W,dtype=np.float32)[None,:]/W;y=np.arange(H,dtype=np.float32)[:,None]/H
    mx=(x*W+84*np.sin(np.pi*y)*(1-x)).astype(np.float32)
    my=(y*H+72*(x-.72)**2*np.sin(np.pi*y)).astype(np.float32)
    arr=cv2.remap(arr,mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE);del mx,my
    # Intermediate focus falloff: 20px max at 4K, with a protected right side.
    focus=np.clip((.78*(1-x)+.28*y-.27)/.79,0,1)**1.55*20
    result=np.zeros(arr.shape,np.float32)
    levels=[0,3,8,14,20]
    for j,sigma in enumerate(levels):
        low=levels[max(0,j-1)];high=levels[min(len(levels)-1,j+1)]
        weight=np.where(focus<=sigma,np.clip((focus-low)/max(sigma-low,1e-6),0,1) if j else 1,np.clip((high-focus)/max(high-sigma,1e-6),0,1) if j<len(levels)-1 else 1).astype(np.float32)
        layer=cv2.GaussianBlur(arr,(0,0),sigma) if sigma else arr
        for c in range(3):result[:,:,c]+=layer[:,:,c]*weight
        del layer,weight
    del arr
    sample=result[440:1100,2500:3700].mean();gain=float(np.clip(128/max(sample,1),.85,1.35))
    light=(.045+.955*np.clip((x-.04)/.76,0,1)**1.15)*(1-.66*np.clip((y-.48)/.52,0,1)**1.7)
    for c,base in enumerate((7,10,15)):result[:,:,c]=result[:,:,c]*gain*light+base*(1-light)
    return Image.fromarray(np.uint8(np.clip(result,0,255)))

def main():
    p=argparse.ArgumentParser();p.add_argument('--all',action='store_true');p.add_argument('--only',nargs='+',choices=list(STUDIOS),help='Regenerate selected studios');p.add_argument('--local',type=Path,help='Use local folders named by studio slug instead of APIs');p.add_argument('--output',type=Path,default=ROOT/'output');p.add_argument('--no-tmdb-anime',action='store_true');p.add_argument('--fanart',action='store_true',help='Prompt for optional Fanart.tv project key');p.add_argument('--reuse',action='store_true',help='Render previously saved full-resolution cards without API calls');args=p.parse_args()
    if args.all:p.error("This targeted package does not support --all")
    if args.only and any(x not in TARGETS for x in args.only):p.error("Only the seven revision studios are enabled")
    if not args.only:args.only=list(TARGETS)
    session=requests.Session(); token=None if (args.local or args.reuse) else getpass.getpass('TMDB API read access token (not password): ').strip()
    fanart_key=getpass.getpass('Fanart.tv project key: ').strip() if not (args.local or args.reuse) else ''
    def tm(path,**params):
        r=session.get('https://api.themoviedb.org/3/'+path,params=params,headers={'Authorization':'Bearer '+token},timeout=25);r.raise_for_status();return r.json()
    from artwork import Art
    aliases={
        'a-1-pictures':['A-1 Pictures'], 'bones':['BONES','BONES Film'],
        'cloverworks':['CloverWorks'], 'comix-wave-films':['CoMix Wave Films'],
        'kyoto-animation':['Kyoto Animation'], 'madhouse':['Madhouse'], 'mappa':['MAPPA'],
        'pa-works':['P.A. Works','P.A.WORKS'], 'production-ig':['Production I.G'],
        'shaft':['SHAFT'], 'sunrise':['SUNRISE'], 'trigger':['TRIGGER','Studio Trigger'],
        'ufotable':['ufotable'], 'white-fox':['White Fox'], 'wit-studio':['WIT Studio']}
    def norm(s):return ''.join(c.lower() for c in (s or '') if c.isalnum())
    def anime_titles(slug):
        names=aliases[slug]; ids=set()
        for name in names:
            for h in tm('search/company',query=name).get('results',[]):
                if norm(h['name']) in {norm(n) for n in names}:
                    country=tm('company/'+str(h['id'])).get('origin_country')
                    if country in ('JP',''):ids.add(str(h['id']))
        if not ids:raise ValueError('No exact TMDB studio match; use local artwork or review company name')
        print(slug,'TMDB companies:',','.join(sorted(ids)))
        results=[]
        for kind in ('movie','tv'):
            for page in (1,2,3):
                data=tm('discover/'+kind,with_companies='|'.join(sorted(ids)),with_genres='16',with_original_language='ja',sort_by='popularity.desc',include_adult='false',page=page)
                results.extend((h,kind) for h in data.get('results',[]))
                if page>=data.get('total_pages',1):break
        yield from sorted(results,key=lambda pair:pair[0].get('popularity',0),reverse=True)
    curated={}  # Verified studio membership, rather than a narrow title whitelist.
    # Distribution labels often do not appear in TMDB production-company filters.
    # These are selected representative releases; not a claim of exclusive production.
    search_picks={
      'neon':[('Parasite',2019),('Portrait of a Lady on Fire',2019),('Perfect Days',2023),('Anatomy of a Fall',2023),('The Worst Person in the World',2021),('The Quiet Girl',2022),('Robot Dreams',2023),('The Seed of the Sacred Fig',2024),('All the Beauty and the Bloodshed',2022),('Moonage Daydream',2022),('The Biggest Little Farm',2018),('Three Identical Strangers',2018),('Apollo 11',2019),('The Rescue',2021),('Flee',2021),('The Life of Chuck',2024),('The Secret Agent',2025),('Sentimental Value',2025),('I, Tonya',2017),('Colossal',2016),('Wild Rose',2018),('Spencer',2021),('The Painter and the Thief',2020),('The Last Showgirl',2024)],
      'sony-pictures':[('Spider-Man',2002),('Spider-Man 2',2004),('Spider-Man: Into the Spider-Verse',2018),('Spider-Man: Across the Spider-Verse',2023),('Jumanji: Welcome to the Jungle',2017),('Jumanji: The Next Level',2019),('Men in Black',1997),('Ghostbusters',1984),('Ghostbusters: Afterlife',2021),('The Pursuit of Happyness',2006),('The Karate Kid',1984),('The Karate Kid',2010),('Hotel Transylvania',2012),('Cloudy with a Chance of Meatballs',2009),('The Mitchells vs. the Machines',2021),('Vivo',2021),('Uncharted',2022),('The Social Network',2010),('Little Women',2019),('Moneyball',2011),('The Amazing Spider-Man',2012),('Venom',2018),('The Equalizer',2014),('Gran Turismo',2023),('A Beautiful Day in the Neighborhood',2019),('Paddington in Peru',2024)]
    }
    blocked=[]  # Mainstream titles are not excluded for suggestive artwork; reject individual cards instead.
    def selected_movies(slug):
        for title,year in search_picks[slug]:
            results=tm('search/movie',query=title,year=year,include_adult='false').get('results',[])
            exact=[h for h in results if norm(h.get('title'))==norm(title) and str(h.get('release_date',''))[:4]==str(year)]
            if exact:yield exact[0],'movie'
            else:print('No exact title/year:',title,year)
    def image_options(h,kind):
        try:
            data=tm(f'{kind}/{h["id"]}/images',include_image_language='en,null')
            choices=[i for i in data.get('backdrops',[]) if i.get('width',0)>=640 and 1.5<=i.get('aspect_ratio',0)<=2.1]
            choices.sort(key=lambda i:(i.get('iso_639_1')=='en',i.get('vote_count',0),i.get('vote_average',0)),reverse=True)
            for i in choices[:3]:yield i['file_path'],i.get('iso_639_1')
        except requests.RequestException as e:print('Gallery fallback:',type(e).__name__)
        if h.get('backdrop_path'):yield h['backdrop_path'],None
    from artwork import load_rejections
    rejection_path=ROOT/'rejected-artwork.json'
    load_rejections(rejection_path)
    failed=[]
    for slug,s in STUDIOS.items():
        if args.only and slug not in args.only:continue
        if not args.only and not args.all and slug != 'ufotable':continue
        try:
            images=[]; manifest=[]; seen=set()
            card_dir=args.output/'cards'/slug
            if args.reuse:
                manifest=json.loads((card_dir/'manifest.json').read_text(encoding='utf-8'))
                from artwork import REJECTED_URLS, REJECTED_HASHES
                kept=[(i,m) for i,m in enumerate(manifest) if m.get('image') not in REJECTED_URLS and not any((int(m.get('visual_hash','0'),16)^h).bit_count()<=12 for h in REJECTED_HASHES)]
                images=[Image.open(card_dir/f'{i+1:03}.webp').convert('RGB') for i,m in kept]
                manifest=[m for i,m in kept]
            elif args.local:
                for f in sorted((args.local/slug).glob('*')):
                    try: images.append(Image.open(f).convert('RGB'));manifest.append({'file':str(f)})
                    except Exception:continue
            elif s['group']=='anime-discover':
                images,manifest=retrieve(session,slug,s['id'],tm,blocked,curated,fanart_key,not args.no_tmdb_anime)
            else:
                if slug in search_picks:titles=selected_movies(slug)
                elif s['group']=='studios':
                    titles=((h,'movie') for page in (1,2,3) for h in tm('discover/movie',with_companies=s['id'],sort_by='popularity.desc',include_adult='false',page=page)['results'])
                else:titles=anime_titles(slug)
                art=Art(session,tm,fanart_key)
                for h,kind in titles:
                    if len(images)>=49:break
                    title=h.get('title') or h.get('name') or ''
                    if h.get('adult'):continue
                    if slug in curated and norm(title) not in {norm(t) for t in curated[slug]}:continue
                    released=h.get('release_date') or h.get('first_air_date') or ''
                    if not released or released>date.today().isoformat():continue
                    key=(kind,h['id'])
                    if key in seen:continue
                    seen.add(key)
                    for im,record in art.select(kind,h['id']):
                        images.append(im);manifest.append(dict(record,title=title,tmdb_id=h['id'],type=kind,popularity=h.get('popularity',0),vote_count=h.get('vote_count',0),vote_average=h.get('vote_average',0)))
                        print(slug,len(images),title,record['artwork_provider'],record['artwork_type'])
            from quality import filter_cards
            images,manifest,dropped=filter_cards(images,manifest,slug,legacy=args.reuse)
            report=args.output/'audit';report.mkdir(parents=True,exist_ok=True)
            (report/f'{slug}.json').write_text(json.dumps(dropped,indent=2,ensure_ascii=False),encoding='utf-8')
            print(slug,'quality filter removed',len(dropped),'cards')
            if len(images)<6:raise ValueError(f'Only {len(images)} usable images; need at least six')
            if not args.reuse:
                card_dir.mkdir(parents=True,exist_ok=True)
                for i,im in enumerate(images):im.save(card_dir/f'{i+1:03}.webp',lossless=True)
                (card_dir/'manifest.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False),encoding='utf-8')
            out=args.output/s['group']/'backdrops'/f'{slug}.webp';out.parent.mkdir(parents=True,exist_ok=True)
            placement=[]
            render(images,records=manifest,slug=slug,placement=placement).save(out,format="WEBP",quality=94,method=4)
            out.with_suffix('.sources.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False),encoding='utf-8')
            out.with_suffix('.placement.json').write_text(json.dumps(placement,indent=2,ensure_ascii=False),encoding='utf-8')
            print('Saved',out,'unique retrieved:',len(images),'placed:',len(placement))
            sheet=Image.new('RGB',(1200,((len(images)+3)//4)*190),'#17191c'); draw=ImageDraw.Draw(sheet)
            for i,im in enumerate(images):
                x=(i%4)*300;y=(i//4)*190;sheet.paste(ImageOps.fit(im,(294,165)),(x,y));draw.text((x+3,y+167),str(i+1)+' '+str(manifest[i].get('title',''))[:35].encode('ascii','replace').decode(),fill='white')
            review=args.output/'review';review.mkdir(exist_ok=True);sheet.save(review/f'{slug}.jpg',quality=90)
        except Exception as e:
            failed.append(slug);print('FAILED',slug,type(e).__name__,str(e).split('?')[0])
    print('DRAFT ONLY: review every unshaded sheet before hosting. Use reject.py to remove individual cards.')
    if failed:raise SystemExit('Failed studios: '+', '.join(failed))
if __name__=='__main__':main()
