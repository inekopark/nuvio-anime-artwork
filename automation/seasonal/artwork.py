"""Select title-bearing promotional artwork; no trailer or episode endpoints."""
import io,time,json
from pathlib import Path
REJECTED_URLS=set()
REJECTED_HASHES=[]
def load_rejections(path):
    global REJECTED_URLS, REJECTED_HASHES
    data=json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).exists() else {}
    REJECTED_URLS=set(data.get("urls",[]))
    REJECTED_HASHES=[int(h,16) for h in data.get("hashes",[])]

from PIL import Image,ImageOps,ImageDraw
import requests

class Art:
    def __init__(self,session,tm,key):
        self.s=session; self.tm=tm; self.key=key; self.cache={}; self.used=set(); self.hashes=[]; self.galleries={}
    def get(self,url,**kw):
        try:
            r=self.s.get(url,timeout=18,**kw)
            if r.status_code==429:
                try: delay=min(60,max(2,int(r.headers.get('Retry-After','5'))))
                except ValueError: delay=5
                time.sleep(delay);r=self.s.get(url,timeout=18,**kw)
            r.raise_for_status();return r.json()
        except (requests.RequestException,ValueError):return {}
    def image(self,url,logo=False):
        if not isinstance(url,str) or not url.startswith('https://') or url in REJECTED_URLS:return None
        try:
            r=self.s.get(url,timeout=20);r.raise_for_status();im=Image.open(io.BytesIO(r.content));im.load()
            w,h=im.size
            if logo:
                im=im.convert('RGBA'); a=im.getchannel('A'); box=a.getbbox()
                if not box or a.getextrema()[0]==255:return None
                im=im.crop(box)
                return im if im.width>=100 else None
            if w<640 or h<350 or not 1.5<=w/h<=2.15:return None
            return im.convert('RGB')
        except (requests.RequestException,OSError,ValueError):return None
    def fan(self,kind,id):
        if not id or not self.key:return {}
        k=(kind,str(id))
        if k not in self.cache:
            self.cache[k]=self.get('https://webservice.fanart.tv/v3.2/'+kind+'/'+str(id),headers={'api-key':self.key})
            time.sleep(.35)
        return self.cache[k]
    @staticmethod
    def ranked(rows):
        def votes(r):
            try:return int(r.get('likes',r.get('vote_count',0)) or 0)
            except (ValueError,TypeError):return 0
        return sorted((r for r in rows if isinstance(r,dict)),key=lambda r:(r.get('lang',r.get('iso_639_1'))=='en',votes(r)),reverse=True)
    def combine(self,bg,logo):
        bg=ImageOps.fit(bg,(1280,720),Image.Resampling.LANCZOS).convert('RGBA')
        logo=logo.copy();logo.thumbnail((670,230),Image.Resampling.LANCZOS)
        # A soft local shadow keeps official transparent logos readable.
        from PIL import ImageFilter
        layer=Image.new('RGBA',bg.size);x=(1280-logo.width)//2;y=690-logo.height
        shadow=Image.new('RGBA',logo.size,(0,0,0,0));shadow.putalpha(logo.getchannel('A'))
        layer.alpha_composite(shadow,(x,y+3));bg=Image.alpha_composite(bg,layer.filter(ImageFilter.GaussianBlur(10)));bg.alpha_composite(logo,(x,y));return bg.convert('RGB')
    def select(self,kind,tid,tvdb=None,imdb=None,z=None,allow_tmdb=True,max_images=1):
        z=z or {}; candidates=[]; logos=[]; backgrounds=[]
        def add(rows,provider,typ,target):
            for r in self.ranked(rows):
                lang=r.get('lang',r.get('iso_639_1'))
                if lang not in ('en','00','',None,'ja'):continue
                url=r.get('url')
                if not url and r.get('file_path'):url='https://image.tmdb.org/t/p/original'+r['file_path']
                if url:target.append((url,provider,typ,lang))
        f=self.fan('movies',tid or imdb) if kind=='movie' else self.fan('tv',tvdb)
        for k in ('moviethumb','tvthumb'):add(f.get(k,[]),'Fanart.tv',k,candidates)
        for k in ('hdmovielogo','movielogo','hdtvlogo','clearlogo'):add(f.get(k,[]),'Fanart.tv',k,logos)
        for k in ('moviebackground','showbackground'):add(f.get(k,[]),'Fanart.tv',k,backgrounds)
        for r in z.get('images',[]) or []:
            t=str(r.get('coverType','')).lower();url=r.get('url','');p='AniZip'
            if 'tmdb.org' in url or 'themoviedb.org' in url:
                if not allow_tmdb:continue
                p='TMDB via AniZip'
            if t=='clearlogo':add([r],p,t,logos)
            elif t=='fanart':add([r],p,t,backgrounds)
        gallery={}
        if allow_tmdb and tid:
            try:
                k=(kind,tid)
                if k not in self.galleries:self.galleries[k]=self.tm(f'{kind}/{tid}/images',include_image_language='en,ja,null')
                gallery=self.galleries[k]
            except (requests.RequestException,ValueError):pass
        # English-language backdrops are a title-bearing heuristic, not proof.
        add([r for r in gallery.get('backdrops',[]) if r.get('iso_639_1')=='en'],'TMDB','localized backdrop',candidates)
        add(gallery.get('logos',[]),'TMDB','logo',logos)
        add([r for r in gallery.get('backdrops',[]) if not r.get('iso_639_1')],'TMDB','background',backgrounds)
        found=[]
        def accept(item,im,logo=None):
            url,p,t,lang=item;self.used.add(url)
            # Reject exact or near-identical compositions across providers.
            gray=ImageOps.fit(im.convert('L'),(17,16),Image.Resampling.LANCZOS)
            pixels=list(gray.getdata()); sig=0
            for y in range(16):
                for x in range(16):sig=(sig<<1)|int(pixels[y*17+x]>pixels[y*17+x+1])
            if any((sig^old).bit_count()<=12 for old in self.hashes+REJECTED_HASHES):return
            self.hashes.append(sig)
            m={'image':url,'artwork_provider':p,'artwork_type':t,'image_language':lang,'width':im.width,'height':im.height,'visual_hash':format(sig,'064x')}
            if logo:m.update(logo_url=logo[0],logo_provider=logo[1],artwork_type='composited '+t)
            found.append((im,m))
        # Native Fanart thumbnails, then logo-backed non-TMDB art, then localized TMDB, then composites from TMDB.
        for item in [c for c in candidates if c[1]=='Fanart.tv']:
            if item[0] in self.used:continue
            im=self.image(item[0]);
            if im:accept(item,im)
            if len(found)>=max_images:return found
        chosen=None
        for l in logos[:12]:
            logo=self.image(l[0],True)
            if logo:chosen=(l,logo);break
        for item in [b for b in backgrounds if not b[1].startswith('TMDB')]:
            if not chosen or item[0] in self.used:continue
            im=self.image(item[0])
            if im:accept(item,self.combine(im,chosen[1]),chosen[0])
            if len(found)>=max_images:return found
        for item in [c for c in candidates if c[1]=='TMDB']:
            if item[0] in self.used:continue
            im=self.image(item[0]);
            if im:accept(item,im)
            if len(found)>=max_images:return found
        for item in [b for b in backgrounds if b[1].startswith('TMDB')]:
            if not chosen or item[0] in self.used:continue
            im=self.image(item[0])
            if im:accept(item,self.combine(im,chosen[1]),chosen[0])
            if len(found)>=max_images:return found
        return found
