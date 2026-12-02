"""Rank positions using projected area, visible fraction, light and focus."""
import math,re
import numpy as np
import cv2

FLAGS={
 'ufotable':['demon slayer','fate/zero','unlimited blade works','heaven\'s feel','garden of sinners','god eater','tales of zestiria','katsugeki'],
 'shaft':['bakemonogatari','monogatari','madoka magica','nisekoi','march comes in like a lion','denpa onna','ground control to psychoelectric girl','kizumonogatari'],
 'kyoto-animation':['violet evergarden','a silent voice','k-on','hyouka','clannad','dragon maid','sound! euphonium'],
 'comix-wave-films':['your name','weathering with you','suzume','5 centimeters per second','garden of words'],
 'a24':['everything everywhere all at once','hereditary','midsommar','moonlight','past lives','the green knight','uncut gems','the whale','lady bird','ex machina']}
FAMILIES=['monogatari','madoka','nisekoi','higurashi','fate/','violet evergarden','sound! euphonium','dragon maid','haruhi','k-on','clannad','free!','spider-man','star wars','demon slayer','dragon ball','gundam','jujutsu kaisen','my hero academia','naruto','one piece','evangelion','weathering with you','your name','suzume']
def family(title):
    t=title.casefold()
    for f,terms in {
        'the matrix':('the matrix','matrix reloaded','matrix revolutions','matrix resurrections'),
        'blade runner':('blade runner',),
        'ghost in the shell':('ghost in the shell','koukaku kidoutai'),
        'the lord of the rings':('lord of the rings','the hobbit'),
        'avengers':('avengers:', 'the avengers','avengers infinity','avengers endgame'),
        'gabriels inferno':("gabriel's inferno",'gabriel’s inferno'),
    }.items():
        if any(term in t for term in terms): return f
    aliases={
        'sword art online':('sword art online','sao alternative'),
        'kaguya-sama':('kaguya-sama','kaguya sama'),
        'blue exorcist':('blue exorcist','ao no exorcist'),
        'black butler':('black butler','kuroshitsuji'),
        'fairy tail':('fairy tail',),
        'seven deadly sins':('seven deadly sins','nanatsu no taizai'),
        're:zero':('re:zero','re: zero','rezero'),
        'steins;gate':('steins;gate','steins gate'),
        'chainsaw man':('chainsaw man',),
        'code geass':('code geass',),
        'gintama':('gintama',),
        'inuyasha':('inuyasha','yashahime'),
        'love live':('love live',),
        'little witch academia':('little witch academia',),
        'gridman':('gridman','dynazenon'),
        'monogatari':('bakemonogatari','nisemonogatari','nekomonogatari','kizumonogatari','owarimonogatari','hanamonogatari','tsukimonogatari','koyomimonogatari','monogatari series','monogatari:','monogatari off','zoku owarimonogatari'),
        'madoka':('madoka magica','magia record'),
        'march comes in like a lion':('march comes in like a lion','3-gatsu no lion'),
        'tiger & bunny':('tiger & bunny',),
        'goblin slayer':('goblin slayer',),
    }
    for key,terms in aliases.items():
        if any(term in t for term in terms):return key
    if 'kara no kyoukai' in t or 'garden of sinners' in t:return 'garden of sinners'
    if 'kimetsu no yaiba' in t:return 'demon slayer'
    if 'fate/' in t or 'fate:' in t or 'emiya family' in t:return 'fate/'
    if 'tales of zestiria' in t:return 'tales of zestiria'
    return next((f for f in FAMILIES if f in t),re.sub(r'[^a-z0-9]+',' ',t).strip())
def number(v):
    try:return max(0,float(v or 0))
    except (TypeError,ValueError):return 0

def assign(records,slug,rows,cols,sx,sy,tw,th,matrix):
    W,H=3840,2160
    viewport=np.float32([[0,0],[W,0],[W,H],[0,H]])
    slots=[]
    for r in range(rows):
        for c in range(cols):
            ox,oy=round(c*sx-(r%2)*sx*.5),round(r*sy)
            # Account for clipping on the source canvas before projecting.
            x0,y0=max(0,ox),max(0,oy);x1,y1=min(4800,ox+tw),min(2880,oy+th)
            poly=cv2.perspectiveTransform(np.float32([[[x0,y0],[x1,y0],[x1,y1],[x0,y1]]]),matrix)[0]
            # Approximate inverse of the renderer's mild remap for the score.
            x=poly[:,0]/W;y=poly[:,1]/H
            poly[:,0]-=84*np.sin(np.pi*y)*(1-x);poly[:,1]-=72*(x-.72)**2*np.sin(np.pi*y)
            area=abs(cv2.contourArea(poly));visible,intersection=cv2.intersectConvexConvex(poly,viewport)
            cx,cy=np.mean(poly,axis=0)/[W,H]
            cx,cy=np.clip([cx,cy],0,1)
            light=(.045+.955*np.clip((cx-.04)/.76,0,1)**1.15)*(1-.66*np.clip((cy-.48)/.52,0,1)**1.7)
            blur=np.clip((.78*(1-cx)+.28*cy-.27)/.79,0,1)**1.55*20
            fraction=visible/max(area,1)*(x1-x0)*(y1-y0)/(tw*th)
            central=math.exp(-((cx-.70)/.42)**2-((cy-.49)/.55)**2)
            score=(max(0,fraction)**2)*light*(1-.6*blur/20)*central*math.sqrt(max(0,visible))
            slots.append(dict(row=r,col=c,origin=[ox,oy],center=[round(float(cx),4),round(float(cy),4)],visible_fraction=round(float(fraction),4),visibility=round(float(score),5)))
    slots.sort(key=lambda s:s['visibility'],reverse=True)
    def base(i):
        m=records[i];t=m.get('title','').casefold()
        reach=math.log1p(number(m.get('members') or m.get('vote_count')))
        fav=math.log1p(number(m.get('favorites') or m.get('popularity')))
        rating=number(m.get('score') or m.get('vote_average'))
        flag=any(f in t for f in FLAGS.get(slug,[]))
        # Representative cyberpunk works are especially meaningful on this shelf.
        theme_flag=slug=='cyberpunk' and any(f in t for f in ('cyberpunk: edgerunners','akira','psycho-pass','ghost in the shell: stand alone complex'))
        return reach+.28*fav+.12*rating+3.5*flag+1.65*theme_flag
    from quality import titlekey
    from collections import Counter
    order=sorted(range(len(records)),key=base,reverse=True)
    # Votes are not comparable between movies and series. Alternate their ranked
    # lists when both media are represented, without imposing a card-count quota.
    movies=[i for i in order if records[i].get('type')=='movie']
    shows=[i for i in order if records[i].get('type')=='tv']
    if min(len(movies),len(shows))>=3 and len(movies)+len(shows)==len(order):
        from itertools import zip_longest
        lead,trail=(movies,shows) if base(movies[0])>=base(shows[0]) else (shows,movies)
        order=[i for pair in zip_longest(lead,trail) for i in pair if i is not None]
    ranks={i:1-j/max(1,len(order)-1) for j,i in enumerate(order)}
    fam={i:family(records[i].get('title','')) for i in order}
    for i in order:
        record=records[i]; collection=record.get('tmdb_collection')
        if collection and fam[i]==re.sub(r'[^a-z0-9]+',' ',record.get('title','').casefold()).strip():
            fam[i]='tmdb-collection:'+str(collection)
    keys={i:titlekey(records[i]) for i in order}
    primary=[]; alternate=[]; seen=set()
    for i in order:
        (alternate if keys[i] in seen else primary).append(i);seen.add(keys[i])
    used=Counter(); chosen=[]
    for group in (primary,alternate):
        remaining=set(group)
        while remaining and len(chosen)<len(slots):
            i=max(remaining,key=lambda i:(ranks[i]-.12*used[fam[i]],-i))
            remaining.remove(i);chosen.append(i);used[fam[i]]+=1
    # Anchor the two most popular distinct franchise representatives.
    if len(primary)>=2:
        anchors=[primary[0],next((i for i in primary[1:] if fam[i]!=fam[primary[0]]),primary[1])]
        chosen=anchors+[i for i in chosen if i not in anchors]
    else:anchors=primary[:1]
    slots=slots[:len(chosen)]
    nprimary=min(len(primary),len(chosen)); vmax=max(1,slots[0]['visibility'])
    vis=[s['visibility']/vmax for s in slots]
    edges=[]
    for a,sa in enumerate(slots):
        for b in range(a+1,len(slots)):
            sb=slots[b]; dy=abs(sa['row']-sb['row']);dx=abs(sa['origin'][0]-sb['origin'][0])/sx
            if (dy==0 and dx<=1.05) or (dy==1 and dx<=1.55):
                weight=(1 if dy==0 or dx<=.55 else .45)*(.35+.65*max(vis[a],vis[b]))
                edges.append((a,b,weight))
    def objective(seq):
        score=sum(1.5*vis[j]*ranks[i] for j,i in enumerate(seq))
        for a,b,w in edges:
            if fam[seq[a]]==fam[seq[b]]:score-=.65*w
            if keys[seq[a]]==keys[seq[b]]:score-=1.5*w
        return score
    score=objective(chosen)
    for _ in range(8):
        changed=False
        for a in range(len(anchors),len(chosen)):
            for b in range(a+1,len(chosen)):
                if (a<nprimary)!=(b<nprimary):continue
                chosen[a],chosen[b]=chosen[b],chosen[a];new=objective(chosen)
                if new>score+1e-8:score=new;changed=True
                else:chosen[a],chosen[b]=chosen[b],chosen[a]
        if not changed:break
    for j,(slot,i) in enumerate(zip(slots,chosen)):
        slot.update(card=i+1,title=records[i].get('title',str(i+1)),family=fam[i],popularity_score=round(base(i),4),priority_rank=order.index(i)+1,alternate=j>=nprimary)
    return slots
