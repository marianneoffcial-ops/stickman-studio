import subprocess, shutil, math, textwrap, random, os, wave, re, gc, json, base64, urllib.request, urllib.error
from io import BytesIO
from pathlib import Path
from array import array
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps

FPS=12
MAX_UNIQUE_BACKGROUND_PLATES=100
INK=(29,30,27)
PAPER=(220,211,190)
PALETTE=[(204,194,170),(173,177,153),(166,169,164),(216,207,185),(151,158,145)]
def run(cmd):
    p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    if p.returncode:
        raise RuntimeError((p.stderr or "Render command failed")[-2500:])
def dimensions(ratio):
    presets={"16:9":(1280,720),"9:16":(720,1280),"1:1":(960,960)}
    if ratio in presets: return presets[ratio]
    try:
        a,b=(int(x) for x in ratio.split(":",1))
        if a<1 or b<1: raise ValueError()
        if a>=b: return (1280,max(2,int(round(1280*b/a/2)*2)))
        return (max(2,int(round(1280*a/b/2)*2)),1280)
    except Exception:
        return (1280,720)

def cloudflare_background_dimensions(aspect_ratio, duration_seconds=None):
    """Keep short-form plates detailed; use one 512px billing tile for long-form."""
    width, height = dimensions(aspect_ratio)
    ratio = width / float(height)
    long_form = int(duration_seconds or 0) >= 300
    long_side = 512 if long_form else (768 if ratio >= 1.5 or ratio <= (1.0 / 1.5) else 512)
    if ratio >= 1:
        out_width = long_side
        out_height = max(256, int(round((long_side / ratio) / 8.0) * 8))
    else:
        out_height = long_side
        out_width = max(256, int(round((long_side * ratio) / 8.0) * 8))
    return out_width, out_height

def font(size,bold=False):
    paths=["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
           "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"]
    for p in paths:
        if Path(p).exists(): return ImageFont.truetype(p,size)
    return ImageFont.load_default()
def draw_person(d,x,y,scale,color,phase,pose=0,role='',action='idle',expression='neutral'):
    """Draw a consistent inked character with articulated, gently animated limbs."""
    q=scale
    # A small double-step body bounce gives the torso weight while the legs stay grounded.
    upper_y=float(y - (abs(math.sin(phase*2))*2.5*q if action=='walk' else 0.0))
    outline=max(2,int(5*q)); limb=max(3,int(5*q))
    cx=float(x); head_y=float(upper_y-151*q); radius=34*q
    breath=math.sin(phase*2)*2.0*q
    head_tilt=math.sin(phase*1.4)*2.0*q
    # The recurring hero is a true stick figure: open, unfilled body silhouette,
    # one ink stroke for the torso, and articulated line limbs. Scene roles are
    # expressed through props and actions rather than turning the hero into a
    # block-bodied cartoon person.
    neck=(cx,head_y+radius-1*q)
    waist=(cx,upper_y+4*q)
    d.line((neck,waist),fill=INK,width=max(3,int(6*q)))
    # Wardrobe stays minimal: a small muted scarf and a narrow sash, never
    # a filled jacket or solid torso. The black stick-body remains visible.
    scarf_y=neck[1]+2*q
    d.polygon([(cx-10*q,scarf_y),(cx+10*q,scarf_y),
               (cx+5*q,scarf_y+9*q),(cx-5*q,scarf_y+9*q)],
              fill=color,outline=INK)
    d.line((cx+3*q,scarf_y+7*q,cx+12*q,scarf_y+21*q),
           fill=color,width=max(2,int(5*q)))
    d.line((cx-2*q,upper_y-91*q,cx+3*q,upper_y-35*q),
           fill=color,width=max(2,int(4*q)))
    sway=math.sin(phase)
    shoulder_l=(cx-3*q,upper_y-100*q+breath); shoulder_r=(cx+3*q,upper_y-100*q+breath)
    hip_l=(cx-2*q,upper_y+1*q); hip_r=(cx+2*q,upper_y+1*q)
    # Jointed arms: shoulder, elbow and hand positions change smoothly by action.
    if action=='walk':
        arm=26*q*sway; leg=25*q*sway
        elbows=[(cx-43*q+arm*.35,upper_y-65*q),(cx+43*q-arm*.35,upper_y-65*q)]
        hands=[(cx-48*q+arm,upper_y-26*q),(cx+48*q-arm,upper_y-26*q)]
    elif action=='point':
        leg=3*q*sway
        elbows=[(cx-43*q,upper_y-64*q),(cx+46*q,upper_y-116*q)]
        hands=[(cx-54*q,upper_y-34*q),(cx+76*q,upper_y-129*q+4*q*sway)]
    elif action=='present':
        reach=(.5-.5*math.cos(phase))*5*q
        leg=3*q*sway
        elbows=[(cx-43*q,upper_y-64*q),(cx+46*q+reach,upper_y-116*q)]
        hands=[(cx-54*q,upper_y-34*q),(cx+76*q+reach,upper_y-129*q+4*q*sway)]
    elif action=='reveal':
        # The raised hand eases upward, holds, then settles instead of remaining static.
        lift=(.5-.5*math.cos(phase))*7*q
        leg=3*q*sway
        elbows=[(cx-43*q,upper_y-66*q),(cx+38*q,upper_y-121*q-lift*.55)]
        hands=[(cx-55*q,upper_y-34*q),(cx+43*q,upper_y-163*q-lift+5*q*sway)]
        head_tilt-=3*q+math.sin(phase)*1.2*q
    elif action=='ponder':
        # A restrained chin-touch and head tilt create a living thinking pose.
        nod=math.sin(phase*1.5)*2.2*q
        leg=2*q*sway
        elbows=[(cx-38*q,upper_y-67*q),(cx+35*q,upper_y-73*q+nod)]
        hands=[(cx-30*q,upper_y-44*q),(cx+18*q,upper_y-119*q+nod+3*q*sway)]
        head_tilt+=5*q
    elif action in ('study','observe'):
        leg=2*q*sway
        elbows=[(cx-36*q,upper_y-68*q),(cx+36*q,upper_y-68*q)]
        hands=[(cx-28*q,upper_y-45*q),(cx+28*q,upper_y-45*q)]
    elif action=='turn':
        leg=7*q*sway
        elbows=[(cx-43*q+5*q*sway,upper_y-59*q),(cx+42*q-5*q*sway,upper_y-68*q)]
        hands=[(cx-52*q+6*q*sway,upper_y-18*q),(cx+48*q-6*q*sway,upper_y-29*q)]
    elif action=='gesture':
        # Alternating arm emphasis gives speeches a readable, gentle cadence.
        emphasis=math.sin(phase*2)
        leg=4*q*sway
        elbows=[(cx-46*q,upper_y-83*q+7*q*sway),(cx+46*q,upper_y-80*q-7*q*sway)]
        hands=[(cx-67*q,upper_y-104*q+10*q*sway),(cx+68*q,upper_y-101*q-10*q*sway-5*q*max(0,emphasis))]

    else:
        leg=5*q*sway
        elbows=[(cx-40*q+5*q*sway,upper_y-60*q),(cx+40*q-5*q*sway,upper_y-60*q)]
        hands=[(cx-49*q+6*q*sway,upper_y-8*q),(cx+49*q-6*q*sway,upper_y-8*q)]
    for shoulder,elbow,hand in ((shoulder_l,elbows[0],hands[0]),(shoulder_r,elbows[1],hands[1])):
        d.line((shoulder,elbow,hand),fill=INK,width=limb,joint='curve')
        rr=max(2,3*q)
        d.ellipse((elbow[0]-rr,elbow[1]-rr,elbow[0]+rr,elbow[1]+rr),fill=INK)
        d.ellipse((hand[0]-rr,hand[1]-rr,hand[0]+rr,hand[1]+rr),fill=INK)
        # Small cuff marks make hand/arm direction legible at normal viewing size.
        d.line((hand[0]-3*q,hand[1],hand[0]+3*q,hand[1]),fill=color,width=max(1,int(2*q)))
    # Bent legs with knees and simple shoes; walking feet lift alternately
    # so the character reads as stepping forward rather than sliding.
    if action=='walk':
        lift_l=max(0.0,sway)*12*q
        lift_r=max(0.0,-sway)*12*q
    else:
        lift_l=lift_r=0.0
    knee_l=(cx-20*q-leg*.55,y+83*q-lift_l*.48)
    knee_r=(cx+20*q+leg*.55,y+83*q-lift_r*.48)
    foot_l=(cx-34*q-leg,y+174*q-lift_l)
    foot_r=(cx+34*q+leg,y+174*q-lift_r)
    d.line((hip_l,knee_l,foot_l),fill=INK,width=limb,joint='curve')
    d.line((hip_r,knee_r,foot_r),fill=INK,width=limb,joint='curve')
    for px,py in (knee_l,knee_r):
        rr=max(2,3*q); d.ellipse((px-rr,py-rr,px+rr,py+rr),fill=INK)
    d.line((foot_l[0],foot_l[1],foot_l[0]+15*q,foot_l[1]),fill=INK,width=max(3,int(7*q)))
    d.line((foot_r[0],foot_r[1],foot_r[0]+15*q,foot_r[1]),fill=INK,width=max(3,int(7*q)))
    # Round head, expressive brows and a blink on a slow cycle.
    hx=cx+head_tilt; hy=head_y+breath*.35
    d.ellipse((hx-radius,hy-radius,hx+radius,hy+radius),fill=(244,240,226),outline=INK,width=outline)
    blink=(math.sin(phase*1.7+0.6)>.985)
    eye_y=hy-4*q
    if blink:
        d.line((hx-17*q,eye_y,hx-8*q,eye_y),fill=INK,width=max(2,int(3*q)))
        d.line((hx+8*q,eye_y,hx+17*q,eye_y),fill=INK,width=max(2,int(3*q)))
    else:
        d.ellipse((hx-17*q,eye_y-4*q,hx-8*q,eye_y+5*q),fill=INK)
        d.ellipse((hx+8*q,eye_y-4*q,hx+17*q,eye_y+5*q),fill=INK)
    # Facial features are driven by the narrative beat, not one repeated smile.
    if expression == 'surprised':
        d.arc((hx-22*q,hy-29*q,hx-4*q,hy-12*q),190,350,fill=INK,width=max(2,int(3*q)))
        d.arc((hx+4*q,hy-29*q,hx+22*q,hy-12*q),190,350,fill=INK,width=max(2,int(3*q)))
        d.ellipse((hx-7*q,hy+8*q,hx+7*q,hy+25*q),outline=INK,width=max(2,int(2*q)))
    elif expression == 'concerned':
        d.line((hx-21*q,hy-13*q,hx-6*q,hy-19*q),fill=INK,width=max(2,int(3*q)))
        d.line((hx+6*q,hy-19*q,hx+21*q,hy-13*q),fill=INK,width=max(2,int(3*q)))
        d.arc((hx-10*q,hy+13*q,hx+10*q,hy+27*q),195,345,fill=INK,width=max(2,int(2*q)))
    elif expression == 'weary':
        d.line((hx-21*q,hy-13*q,hx-6*q,hy-11*q),fill=INK,width=max(2,int(3*q)))
        d.line((hx+6*q,hy-11*q,hx+21*q,hy-13*q),fill=INK,width=max(2,int(3*q)))
        d.line((hx-8*q,hy+17*q,hx+8*q,hy+17*q),fill=INK,width=max(2,int(2*q)))
    elif expression == 'resolved':
        d.line((hx-21*q,hy-17*q,hx-6*q,hy-12*q),fill=INK,width=max(2,int(3*q)))
        d.line((hx+6*q,hy-12*q,hx+21*q,hy-17*q),fill=INK,width=max(2,int(3*q)))
        d.line((hx-9*q,hy+16*q,hx+9*q,hy+16*q),fill=INK,width=max(2,int(3*q)))
    else:
        brow_l=(hx-20*q,hy-18*q,hx-5*q,hy-10*q)
        brow_r=(hx+5*q,hy-18*q,hx+20*q,hy-10*q)
        d.arc(brow_l,195,340,fill=INK,width=max(2,int(2*q)))
        d.arc(brow_r,200,345,fill=INK,width=max(2,int(2*q)))
        if action in ('study','observe','turn'):
            d.arc((hx-10*q,hy+8*q,hx+10*q,hy+20*q),195,345,fill=INK,width=max(2,int(2*q)))
        elif action in ('gesture','point','present'):
            d.arc((hx-10*q,hy+7*q,hx+10*q,hy+23*q),5,175,fill=INK,width=max(2,int(2*q)))
        else:
            d.arc((hx-10*q,hy+7*q,hx+10*q,hy+21*q),10,170,fill=INK,width=max(2,int(2*q)))
    # A few loose, repeatable hair strokes finish the hand-inked silhouette.
    d.arc((hx-29*q,hy-39*q,hx+18*q,hy+2*q),185,270,fill=INK,width=max(2,int(3*q)))
    d.line((hx-22*q,hy-29*q,hx-8*q,hy-43*q,hx+4*q,hy-31*q),fill=INK,width=max(2,int(3*q)))

def scene_description(scene):
    """Return the scene-specific visual anchor without repeating the shared story title."""
    scene = scene or {}
    visual = str(scene.get("visual", "")).strip()
    if not visual:
        prompt = str(scene.get("visual_prompt", ""))
        match = re.search(r"Background and story action:\s*(.*?)\s*Shot composition:", prompt, re.I | re.S)
        visual = match.group(1).strip() if match else prompt
    if not visual:
        visual = str(scene.get("title", "")).strip()
    return visual.strip().lower()


def contains_any(text, terms):
    """Match complete words/phrases, avoiding false positives such as restrained/train."""
    value = str(text or "").lower()
    return any(re.search(r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])", value)
               for term in terms)



def scene_transport_kind(prompt):
    """Choose one dominant transport motif so mixed keywords cannot stack props."""
    p = str(prompt or "").lower()
    if contains_any(p, ("ship", "vessel", "boat", "ocean", "sea", "sail", "coast")):
        return "sea"
    if contains_any(p, ("train", "railway", "locomotive", "carriage")):
        return "rail"
    if contains_any(p, ("aircraft", "airplane", "plane", "parachute", "flight", "pilot")):
        return "air"
    return "none"



def scene_background_mode(prompt,index=0):
    """Return one dominant environment for a scene's background illustration."""
    if contains_any(prompt, ('fire','flame','smoke','conflagration','burn','1666','pudding lane','bakery','firebreak')): return 6
    if contains_any(prompt, ('ship','vessel','boat','ocean','sea','sail')): return 2
    if contains_any(prompt, ('library','archive','book','scholar','manuscript','document','ledger','letter','paper')): return 3
    if contains_any(prompt, ('map','atlas','chart','route')): return 5
    if contains_any(prompt, ('mosque','palace','temple','cathedral','monument','architecture')): return 0
    if contains_any(prompt, ('market','street','city','cairo','town','crowd','london','lane','timber-framed','medieval')): return 1
    if contains_any(prompt, ('snow','ice','antarctic','winter','mountain','desert','sahara','dune')): return 4
    return index%6


def draw_background(im,d,index,phase,scene=None,closeup=False):
    w,h=im.size; base=PALETTE[index%len(PALETTE)]
    im.paste(base,(0,0,w,h))
    if closeup:
        # Object close-ups use a quiet illustrated tabletop/paper stage rather than
        # repeating the full landscape, buildings and secondary story props.
        d.rectangle((0,h*.64,w,h),fill=(177,166,142))
        d.line((0,h*.64,w,h*.64),fill=(83,78,67),width=max(2,int(w*.002)))
        d.line((0,h*.665,w,h*.665),fill=(207,195,169),width=max(1,int(w*.001)))
        # Sparse hand-drawn grain marks keep the surface tactile but uncluttered.
        rng=random.Random(index+4401)
        for _ in range(max(18,w//35)):
            x=rng.randrange(w); y=rng.randrange(int(h*.68),h)
            d.line((x,y,x+rng.randrange(4,18),y-rng.randrange(0,3)),fill=(145,133,111),width=1)
        return
    horizon=int(h*.69)
    # Keep the ground plane neutral. Each semantic setting below draws its own
    # silhouette; a generic mountain skyline behind every setting caused visual
    # contradictions (for example, indoor archives with outdoor hills).
    d.rectangle((0,horizon,w,h),fill=(184,176,151))
    # scene-specific landmark silhouettes
    prompt=scene_description(scene)
    mode=scene_background_mode(prompt,index)
    if mode==0: # old tower
        x=int(w*.72); bw=int(w*.13)
        d.rectangle((x,h*.25,x+bw,h*.73),fill=(157,151,132),outline=INK,width=5)
        d.polygon([(x-12,h*.25),(x+bw/2,h*.12),(x+bw+12,h*.25)],fill=(120,119,105),outline=INK)
        for yy in [.36,.48,.60]: d.rectangle((x+bw*.35,h*yy,x+bw*.62,h*(yy+.07)),fill=(55,59,54),outline=INK,width=2)
    elif mode==1: # city / street
        for j in range(5):
            x=int(w*(.06+j*.18)); hh=int(h*(.20+(j%3)*.06))
            d.rectangle((x,horizon-hh,x+w*.12,horizon),fill=(169,160,140),outline=INK,width=4)
            for yy in range(3): d.rectangle((x+w*.025,horizon-hh+yy*24,x+w*.05,horizon-hh+yy*24+12),fill=(75,78,70))
            if contains_any(prompt, ('london','lane','timber-framed','medieval')):
                # Tudor-era timber framing gives London street scenes a distinct silhouette.
                d.line((x+4,horizon-hh+4,x+w*.12-4,horizon-4),fill=(83,72,59),width=max(3,int(w*.003)))
                d.line((x+w*.12-4,horizon-hh+4,x+4,horizon-4),fill=(83,72,59),width=max(3,int(w*.003)))
                d.line((x+4,horizon-hh+hh*.48,x+w*.12-4,horizon-hh+hh*.48),fill=(83,72,59),width=max(3,int(w*.003)))
    elif mode==2: # sea / ship, with restrained bobbing and moving wave lines
        d.rectangle((0,h*.48,w,h*.72),fill=(142,154,147))
        shift=math.sin(phase)*w*.022; bob=math.sin(phase*2)*h*.008
        d.polygon([(w*.2+shift,h*.59+bob),(w*.72+shift,h*.59+bob),(w*.63+shift,h*.68+bob),(w*.29+shift,h*.68+bob)],fill=(83,85,78),outline=INK,width=4)
        d.line((w*.47+shift,h*.58+bob,w*.47+shift,h*.28+bob),fill=INK,width=5)
        d.polygon([(w*.48+shift,h*.29+bob),(w*.65+shift,h*.52+bob),(w*.48+shift,h*.52+bob)],fill=(211,201,179),outline=INK,width=3)
        for j in range(7):
            xx=((j*.17+phase*.035)%1.15-.08)*w
            yy=h*(.72+j%3*.018)
            d.arc((xx,yy,xx+w*.13,yy+h*.035),185,345,fill=(91,111,107),width=2)
    elif mode==3: # archive / interior
        d.rectangle((w*.08,h*.18,w*.92,h*.72),fill=(190,177,151),outline=INK,width=5)
        for j in range(4):
            x=w*(.14+j*.19)
            d.rectangle((x,h*.26,x+w*.12,h*.68),fill=(126,111,91),outline=INK,width=3)
            for k in range(4): d.rectangle((x+8,h*(.29+k*.09),x+w*.10,h*(.32+k*.09)),fill=(207,194,165))
    elif mode==4: # mountain / wilderness
        d.polygon([(0,h*.72),(w*.2,h*.22),(w*.42,h*.72),(w*.64,h*.16),(w*.92,h*.72)],fill=(128,137,123),outline=INK,width=4)
    elif mode==5: # monumental doorway / map stage
        d.rectangle((w*.61,h*.22,w*.88,h*.74),fill=(147,140,120),outline=INK,width=5)
        d.arc((w*.61,h*.15,w*.88,h*.48),180,360,fill=INK,width=5)
        d.rectangle((w*.70,h*.40,w*.79,h*.74),fill=(65,68,62),outline=INK,width=3)
    elif mode==6: # 1666 London fire: timbered roofs, distant smoke and restrained firelight
        for j in range(6):
            x=w*(.025+j*.165)
            building_w=w*.145
            building_h=h*(.19+(j%3)*.055)
            top=horizon-building_h
            d.rectangle((x,top,x+building_w,horizon),fill=(153,143,122),outline=INK,width=5)
            d.polygon([(x-w*.012,top),(x+building_w*.50,top-h*.075),(x+building_w+w*.012,top)],
                      fill=(119,111,95),outline=INK)
            d.line((x+building_w*.25,top,x+building_w*.25,horizon),fill=(82,77,67),width=3)
            d.line((x+building_w*.72,top,x+building_w*.72,horizon),fill=(82,77,67),width=3)
            for yy in (.28,.43,.57):
                if top < h*yy < horizon:
                    d.rectangle((x+building_w*.42,h*yy,x+building_w*.58,h*yy+h*.055),
                                fill=(66,68,61),outline=INK,width=2)
        # Warm firelight stays attached to the roofline rather than appearing as floating triangles.
        for j in range(5):
            x=w*(.30+j*.105)
            y=horizon-h*(.055+(j%2)*.012)
            flicker=math.sin(phase*2+j)*h*.006
            d.line([(x-w*.012,y+h*.018),(x-w*.006,y+flicker),
                    (x,y-h*.028+flicker),(x+w*.008,y+flicker*.3),
                    (x+w*.014,y+h*.018)],
                   fill=(166,92,63),width=max(5,int(w*.010)),joint="curve")
        # Connected smoke brushstrokes rise from the burning roofline.
        for j in range(4):
            x=w*(.34+j*.12)+math.sin(phase+j)*w*.008
            y=h*(.30+(j%2)*.025)
            drift=math.sin(phase*.7+j)*w*.012
            plume=[(x,y+h*.13),(x-drift*.35,y+h*.05),
                   (x+drift,y-h*.025),(x-drift*.55,y-h*.10)]
            d.line(plume,fill=(158,157,145),width=max(10,int(w*.024)),joint="curve")
            d.line(plume,fill=(120,116,103),width=max(2,int(w*.002)),joint="curve")
        if contains_any(prompt, ('riverside','thames','river','boats')):
            d.rectangle((0,h*.58,w,h*.73),fill=(142,154,147))
            for j in range(7):
                x=w*(.02+j*.15)+math.sin(phase+j)*w*.002
                y=h*(.63+(j%2)*.035)
                d.arc((x,y,x+w*.11,y+h*.04),185,345,fill=(83,105,101),width=3)
    # Distinct foreground props keyed to the actual storyboard description
    if mode==4 and contains_any(prompt, ('camel','caravan','desert','sahara','dune')):
        for j in range(3):
            cx=int(w*(.20+j*.25)); cy=int(h*.64)
            d.ellipse((cx-24,cy-18,cx+28,cy+20),fill=(139,119,91),outline=INK,width=3)
            d.arc((cx-8,cy-44,cx+24,cy+4),180,350,fill=INK,width=4)
            d.line((cx+18,cy-12,cx+31,cy-35),fill=INK,width=3)
    if mode==5 and contains_any(prompt, ('map','atlas','chart','route')):
        d.rounded_rectangle((w*.12,h*.27,w*.48,h*.58),radius=8,fill=(220,207,174),outline=INK,width=4)
        for j in range(5): d.arc((w*(.16+j*.045),h*.31,w*(.31+j*.045),h*.54),20,250,fill=(112,103,82),width=2)
        d.line((w*.18,h*.50,w*.40,h*.35),fill=(139,72,57),width=4)
    if mode==1 and contains_any(prompt, ('market','merchant','shop','gold','coin')):
        for j in range(3):
            xx=w*(.58+j*.11)
            d.rectangle((xx,h*.49,xx+w*.075,h*.67),fill=(151,124,88),outline=INK,width=3)
            d.arc((xx+4,h*.44,xx+w*.07,h*.57),180,360,fill=INK,width=3)
    if mode==0 and contains_any(prompt, ('mosque','palace','temple','monument')):
        d.rectangle((w*.54,h*.43,w*.87,h*.70),fill=(184,171,145),outline=INK,width=4)
        d.arc((w*.61,h*.29,w*.80,h*.56),180,360,fill=INK,width=4)
        for xx in (.61,.70,.79): d.rectangle((w*xx,h*.53,w*(xx+.035),h*.70),fill=(72,72,65),outline=INK,width=2)
    if contains_any(prompt, ('snow','winter','ice','antarctic')):
        rng_snow=random.Random(index+91)
        for _ in range(35):
            sx=rng_snow.randrange(w); sy=rng_snow.randrange(int(h*.62))
            d.ellipse((sx,sy,sx+3,sy+3),fill=(238,234,219))
    # Scene-specific narrative props for the Mansa Musa brief and related historical stories.
    if contains_any(prompt, ('throne','emperor','crowned','king','sovereign')):
        tx,ty=int(w*.48),int(h*.53)
        d.rectangle((tx,ty,tx+int(w*.14),int(h*.74)),fill=(112,86,57),outline=INK,width=4)
        d.arc((tx,ty-int(h*.13),tx+int(w*.14),ty+int(h*.12)),180,360,fill=INK,width=5)
        d.rectangle((tx+int(w*.025),ty+int(h*.06),tx+int(w*.115),ty+int(h*.19)),fill=(157,132,87),outline=INK,width=3)
    if contains_any(prompt, ('gold','nugget','gold dust','golden')):
        for j in range(7):
            gx=int(w*(.57+(j%4)*.055)); gy=int(h*(.66-(j//4)*.025))
            d.ellipse((gx,gy,gx+int(w*.045),gy+int(h*.035)),fill=(171,139,76),outline=INK,width=2)
    if contains_any(prompt, ('staff','scepter','banner')):
        for j in range(3):
            sx=int(w*(.16+j*.055))
            d.line((sx,int(h*.42),sx,int(h*.72)),fill=(139,105,65),width=max(3,int(w*.004)))
            d.ellipse((sx-int(w*.006),int(h*.405),sx+int(w*.006),int(h*.43)),fill=(177,145,82),outline=INK)
def story_prop_kind(prompt):
    """Classify the main non-character object for a readable close-up illustration."""
    p=(prompt or "").lower()
    rules=[
        (("compass","navigation"),"compass"),
        (("fire bucket","water bucket","bucket"),"bucket"),
        (("bakery oven","brick oven","wooden oven","oven","bread peel"),"oven"),
        (("water cask","water barrel","barrel"),"barrel"),
        (("lantern","lamp","light"),"lantern"),
        (("key","keys"),"key"),
        (("watch","pocket watch","clock"),"watch"),
        (("letter","telegram","message slip","sealed paper"),"letter"),
        (("map","chart","atlas","blueprint","route"),"map"),
        (("ledger","journal","record book","account book"),"ledger"),
        (("satchel","travel bag","travel chest","suitcase"),"satchel"),
        (("gear","mechanism","machine","engine"),"gear"),
        (("newspaper","timetable"),"paper"),
        (("oven","bakery","loaf","bread"),"oven"),
        (("fire bucket","water bucket","bucket"),"bucket"),
        (("telescope","spyglass"),"telescope"),
        (("scale","brass weight"),"scale"),
    ]
    for terms,kind in rules:
        if contains_any(p, terms):
            return kind
    return "object"


def draw_primary_story_prop(d,w,h,kind,phase=0.0,center_x=.70,center_y=.49,size_factor=1.0):
    """Draw one oversized, simple inked prop on the right side of the composition."""
    ink=INK
    cx,cy=w*center_x,h*center_y
    unit=min(w,h)*size_factor
    if kind=="map":
        box=(cx-unit*.22,cy-unit*.15,cx+unit*.22,cy+unit*.15)
        d.polygon([(box[0],box[1]+unit*.035),(box[0]+unit*.13,box[1]),(box[2],box[1]+unit*.025),
                   (box[2]-unit*.02,box[3]),(cx,box[3]-unit*.015),(box[0],box[3])],
                  fill=(221,208,177),outline=ink)
        d.line((cx-unit*.16,cy+unit*.075,cx-unit*.07,cy-unit*.035,cx+unit*.02,cy+unit*.045,
                cx+unit*.14,cy-unit*.075),fill=(143,75,59),width=max(3,int(unit*.008)))
        # A small moving marker makes the route legible without adding labels.
        marker_x=cx-unit*.13+((phase%math.tau)/math.tau)*unit*.24
        marker_y=cy+unit*.035-math.sin((phase%math.tau))*unit*.045
        d.ellipse((marker_x-unit*.012,marker_y-unit*.012,marker_x+unit*.012,marker_y+unit*.012),fill=(143,75,59))
        d.ellipse((cx+unit*.105,cy-unit*.11,cx+unit*.15,cy-unit*.065),outline=ink,width=3)
        # A tiny route marker travels along the inked path as the map is studied.
        marker=(phase%(math.tau))/math.tau
        mx=cx-unit*.16+marker*unit*.30
        my=cy+unit*.075-math.sin(marker*math.pi)*unit*.11
        d.ellipse((mx-unit*.014,my-unit*.014,mx+unit*.014,my+unit*.014),fill=(143,75,59),outline=ink,width=2)
    elif kind=="letter":
        d.rounded_rectangle((cx-unit*.18,cy-unit*.19,cx+unit*.18,cy+unit*.19),radius=int(unit*.012),
                            fill=(225,214,187),outline=ink,width=5)
        for j in range(5):
            yy=cy-unit*.10+j*unit*.045
            d.line((cx-unit*.12,yy,cx+unit*(.07 if j%2 else .12),yy-unit*.006),fill=(124,113,94),width=3)
        d.ellipse((cx+unit*.085,cy+unit*.105,cx+unit*.145,cy+unit*.165),fill=(151,83,67),outline=ink,width=3)
        fold=math.sin(phase*1.7)*unit*.009
        d.polygon([(cx+unit*.18,cy-unit*.19),(cx+unit*.18,cy-unit*.10+fold),(cx+unit*.09,cy-unit*.19)],
                  fill=(196,184,157),outline=ink)
    elif kind=="compass":
        r=unit*.19
        d.ellipse((cx-r,cy-r,cx+r,cy+r),fill=(207,196,169),outline=ink,width=6)
        d.ellipse((cx-r*.78,cy-r*.78,cx+r*.78,cy+r*.78),outline=(115,105,86),width=3)
        angle=phase*.85
        tip=(cx+math.sin(angle)*r*.68,cy-math.cos(angle)*r*.68)
        tail=(cx-math.sin(angle)*r*.30,cy+math.cos(angle)*r*.30)
        d.polygon([tip,(cx+unit*.035,cy+unit*.035),tail,(cx-unit*.035,cy+unit*.035)],
                  fill=(143,75,59),outline=ink)
        d.ellipse((cx-unit*.018,cy-unit*.018,cx+unit*.018,cy+unit*.018),fill=ink)
    elif kind=="lantern":
        d.arc((cx-unit*.10,cy-unit*.22,cx+unit*.10,cy+unit*.03),180,360,fill=ink,width=5)
        d.rounded_rectangle((cx-unit*.105,cy-unit*.12,cx+unit*.105,cy+unit*.18),radius=int(unit*.025),
                            fill=(151,139,111),outline=ink,width=5)
        flicker=.5+.5*math.sin(phase*3.1)
        glow=(min(235,int(205+18*flicker)),min(220,int(187+17*flicker)),min(185,int(148+18*flicker)))
        d.rectangle((cx-unit*.065,cy-unit*.075,cx+unit*.065,cy+unit*.12),fill=glow,outline=ink,width=3)
        flame_y=cy+unit*(.015+.012*math.sin(phase*2.4))
        d.ellipse((cx-unit*.018,flame_y-unit*.045,cx+unit*.018,flame_y+unit*.045),fill=(174,126,75),outline=(116,94,66),width=2)
        d.line((cx-unit*.12,cy+unit*.19,cx+unit*.12,cy+unit*.19),fill=ink,width=5)
    elif kind=="key":
        r=unit*.075
        d.ellipse((cx-unit*.19,cy-unit*.075,cx-unit*.04,cy+unit*.075),outline=ink,width=7)
        d.ellipse((cx-unit*.15,cy-unit*.035,cx-unit*.08,cy+unit*.035),outline=ink,width=3)
        key_sway=math.sin(phase*1.3)*unit*.012
        d.line((cx-unit*.04,cy+key_sway,cx+unit*.20,cy-key_sway),fill=ink,width=9)
        d.line((cx+unit*.12,cy-key_sway,cx+unit*.12,cy+unit*.075-key_sway),fill=ink,width=7)
        d.line((cx+unit*.18,cy-key_sway,cx+unit*.18,cy+unit*.05-key_sway),fill=ink,width=7)
    elif kind=="watch":
        r=unit*.17
        d.ellipse((cx-r,cy-r,cx+r,cy+r),fill=(218,207,181),outline=ink,width=6)
        d.ellipse((cx-r*.78,cy-r*.78,cx+r*.78,cy+r*.78),outline=ink,width=3)
        minute=phase*.22
        hour=phase*.018+math.pi*.18
        d.line((cx,cy,cx+math.sin(hour)*r*.43,cy-math.cos(hour)*r*.43),fill=ink,width=5)
        d.line((cx,cy,cx+math.sin(minute)*r*.68,cy-math.cos(minute)*r*.68),fill=ink,width=4)
        d.arc((cx-unit*.04,cy-unit*.24,cx+unit*.04,cy-unit*.14),180,360,fill=ink,width=4)
    elif kind=="ledger":
        d.polygon([(cx-unit*.19,cy-unit*.17),(cx,cy-unit*.14),(cx,cy+unit*.17),(cx-unit*.19,cy+unit*.14)],
                  fill=(170,143,108),outline=ink)
        d.polygon([(cx,cy-unit*.14),(cx+unit*.19,cy-unit*.17),(cx+unit*.19,cy+unit*.14),(cx,cy+unit*.17)],
                  fill=(220,207,178),outline=ink)
        for j in range(5):
            yy=cy-unit*.085+j*unit*.045
            d.line((cx-unit*.15,yy,cx-unit*.035,yy+unit*.005),fill=ink,width=2)
            d.line((cx+unit*.035,yy+unit*.005,cx+unit*.15,yy),fill=ink,width=2)
        d.line((cx,cy-unit*.14,cx,cy+unit*.17),fill=ink,width=4)
        page_lift=math.sin(phase*1.5)*unit*.008
        d.polygon([(cx+unit*.19,cy-unit*.17),(cx+unit*.19,cy-unit*.08+page_lift),
                   (cx+unit*.10,cy-unit*.17)],fill=(191,176,147),outline=ink)
    elif kind=="satchel":
        d.rounded_rectangle((cx-unit*.19,cy-unit*.08,cx+unit*.19,cy+unit*.17),radius=int(unit*.025),
                            fill=(142,117,88),outline=ink,width=6)
        strap_sway=math.sin(phase*1.4)*unit*.012
        d.arc((cx-unit*.10,cy-unit*.20+strap_sway,cx+unit*.10,cy+unit*.06+strap_sway),180,360,fill=ink,width=6)
        d.rectangle((cx-unit*.04,cy-unit*.01,cx+unit*.04,cy+unit*.055),fill=(206,190,155),outline=ink,width=3)
    elif kind=="gear":
        r=unit*.15
        d.ellipse((cx-r,cy-r,cx+r,cy+r),fill=(157,151,132),outline=ink,width=6)
        d.ellipse((cx-r*.36,cy-r*.36,cx+r*.36,cy+r*.36),fill=(215,204,179),outline=ink,width=4)
        for a in range(8):
            angle=math.tau*a/8+phase*.16
            x1=cx+math.cos(angle)*r*.72; y1=cy+math.sin(angle)*r*.72
            x2=cx+math.cos(angle)*r*1.22; y2=cy+math.sin(angle)*r*1.22
            d.line((x1,y1,x2,y2),fill=ink,width=max(4,int(unit*.025)))
    elif kind=="oven":
        d.rounded_rectangle((cx-unit*.20,cy-unit*.17,cx+unit*.20,cy+unit*.19),
                            radius=int(unit*.025),fill=(151,126,96),outline=ink,width=6)
        d.arc((cx-unit*.12,cy-unit*.10,cx+unit*.12,cy+unit*.16),180,360,fill=ink,width=5)
        d.rectangle((cx-unit*.10,cy+unit*.015,cx+unit*.10,cy+unit*.15),
                    fill=(66,61,54),outline=ink,width=4)
        d.ellipse((cx-unit*.045,cy+unit*.065,cx+unit*.045,cy+unit*.12),
                  fill=(171,119,76),outline=(96,72,55),width=3)
        flame_y=cy+unit*(.155+.012*math.sin(phase*2.5))
        d.polygon([(cx,flame_y-unit*.035),(cx-unit*.025,flame_y+unit*.02),
                   (cx+unit*.025,flame_y+unit*.02)],fill=(202,151,91),outline=ink)
    elif kind=="bucket":
        d.polygon([(cx-unit*.15,cy-unit*.06),(cx+unit*.15,cy-unit*.06),
                   (cx+unit*.12,cy+unit*.19),(cx-unit*.12,cy+unit*.19)],
                  fill=(151,124,88),outline=ink)
        d.ellipse((cx-unit*.15,cy-unit*.09,cx+unit*.15,cy-unit*.01),
                  fill=(187,174,145),outline=ink,width=4)
        d.arc((cx-unit*.12,cy-unit*.22,cx+unit*.12,cy+unit*.05),180,360,fill=ink,width=5)
        d.line((cx-unit*.11,cy+unit*.015,cx-unit*.08,cy+unit*.15),fill=(91,80,65),width=3)
        d.line((cx+unit*.11,cy+unit*.015,cx+unit*.08,cy+unit*.15),fill=(91,80,65),width=3)
        water_y=cy+unit*(.035+.08*math.sin(phase*2.0))
        d.line((cx-unit*.09,water_y,cx+unit*.09,water_y),fill=(116,132,126),width=4)
    elif kind=="paper":
        d.rectangle((cx-unit*.18,cy-unit*.20,cx+unit*.18,cy+unit*.20),fill=(223,212,185),outline=ink,width=5)
        for j in range(7):
            yy=cy-unit*.13+j*unit*.04
            d.line((cx-unit*.13,yy,cx+unit*(.08 if j%3==0 else .13),yy),fill=(119,111,94),width=2)
        d.rectangle((cx-unit*.12,cy-unit*.16,cx+unit*.12,cy-unit*.12),outline=(132,77,62),width=2)
        corner=math.sin(phase*1.8)*unit*.01
        d.polygon([(cx+unit*.18,cy-unit*.20),(cx+unit*.18,cy-unit*.09+corner),
                   (cx+unit*.07,cy-unit*.20)],fill=(193,181,154),outline=ink)
    elif kind=="telescope":
        pivot=math.sin(phase*1.2)*.025
        ex=cx+unit*(.17-math.sin(pivot)*.10)
        ey=cy-unit*(.10+math.cos(pivot)*.02)
        d.line((cx-unit*.20,cy+unit*.10,ex,ey),fill=ink,width=max(5,int(unit*.07)))
        d.line((cx-unit*.19,cy+unit*.055,cx+unit*(.19-math.sin(pivot)*.08),cy-unit*(.15+math.cos(pivot)*.02)),fill=(163,148,118),width=max(5,int(unit*.035)))
        d.ellipse((ex-unit*.05,ey-unit*.10,ex+unit*.05,ey),fill=(191,184,162),outline=ink,width=4)
        d.line((cx,cy+unit*.07,cx-unit*.04,cy+unit*.20),fill=ink,width=4)
    elif kind=="barrel":
        d.rounded_rectangle((cx-unit*.16,cy-unit*.18,cx+unit*.16,cy+unit*.18),
                            radius=int(unit*.04),fill=(142,112,81),outline=ink,width=6)
        for offset in (-.10,.10):
            d.arc((cx-unit*.17,cy+unit*offset-unit*.025,cx+unit*.17,cy+unit*offset+unit*.025),
                  0,180,fill=ink,width=4)
        d.ellipse((cx-unit*.12,cy-unit*.18,cx+unit*.12,cy-unit*.12),fill=(178,157,123),outline=ink,width=3)
    elif kind=="scale":
        d.line((cx,cy-unit*.18,cx,cy+unit*.17),fill=ink,width=6)
        beam_angle=math.sin(phase*1.1)*.045
        left=(cx-unit*.17,cy-unit*.08+math.sin(beam_angle)*unit*.17)
        right=(cx+unit*.17,cy-unit*.08-math.sin(beam_angle)*unit*.17)
        d.line((left,right),fill=ink,width=6)
        for side,point in ((-1,left),(1,right)):
            sx,sy=point
            d.line((sx,sy,sx,sy+unit*.12),fill=ink,width=3)
            d.arc((sx-unit*.08,sy+unit*.07,sx+unit*.08,sy+unit*.22),0,180,fill=ink,width=4)
        d.line((cx-unit*.09,cy+unit*.17,cx+unit*.09,cy+unit*.17),fill=ink,width=6)
    else:
        d.rounded_rectangle((cx-unit*.16,cy-unit*.13,cx+unit*.16,cy+unit*.13),radius=int(unit*.025),
                            fill=(190,177,151),outline=ink,width=5)
        d.ellipse((cx-unit*.035,cy-unit*.035,cx+unit*.035,cy+unit*.035),outline=ink,width=3)


def draw_fire_story_motifs(d,w,h,phase,scene):
    """Draw a safe, unmistakable Great Fire of London motif in the background."""
    p = scene_description(scene)
    london_fire = (
        contains_any(p, ("great fire of london", "pudding lane", "firelight", "fire bucket", "firebreak"))
        or (contains_any(p, ("london", "1666")) and contains_any(p, ("smoke", "bakery", "oven")))
    )
    if not london_fire:
        return

    # Firelight clings to the roofline as a continuous painted glow, not floating flame icons.
    for j in range(3):
        x = w*(.59+j*.105)
        y = h*(.625+(j%2)*.012)
        flicker = math.sin(phase*2.2+j)*h*.006
        d.line([(x-w*.014,y+h*.025),(x-w*.007,y+flicker),
                (x,y-h*.018+flicker),(x+w*.008,y+flicker*.35),
                (x+w*.016,y+h*.025)],
               fill=(166,92,63),width=max(5,int(w*.012)),joint="curve")
    # Smoke rises from the fire as irregular, connected brush-like strokes.
    for j in range(4):
        x = w*(.60+j*.075)
        y = h*(.39-(j%2)*.035)+math.sin(phase*1.1+j)*h*.006
        drift = math.sin(phase*.7+j)*w*.012
        plume = [(x,y+h*.18),(x-drift*.35,y+h*.10),
                 (x+drift,y+h*.015),(x-drift*.55,y-h*.075)]
        d.line(plume,fill=(158,157,145),width=max(10,int(w*.026)),joint="curve")
        d.line(plume,fill=(118,119,111),width=max(2,int(w*.002)),joint="curve")
    if contains_any(p, ("firebreak",)):
        # A clear empty strip separates two rooflines.
        d.rectangle((w*.425,h*.43,w*.535,h*.69),fill=(184,176,151))
        d.line((w*.425,h*.69,w*.535,h*.69),fill=INK,width=max(2,int(w*.002)))
    if contains_any(p, ("bakery", "oven", "pudding lane")):
        x,y=w*.72,h*.57
        d.rounded_rectangle((x-w*.055,y-h*.075,x+w*.055,y+h*.035),
                            radius=int(w*.008),fill=(157,126,98),outline=INK,width=4)
        d.arc((x-w*.035,y-h*.075,x+w*.035,y+h*.025),180,360,fill=INK,width=4)
        d.ellipse((x-w*.022,y-h*.018,x+w*.022,y+h*.025),fill=(166,92,63),outline=INK,width=3)
    if contains_any(p, ("fire bucket", "water bucket")):
        x,y=w*.78,h*.63
        d.polygon([(x-w*.025,y-h*.045),(x+w*.025,y-h*.045),
                   (x+w*.018,y+h*.035),(x-w*.018,y+h*.035)],
                  fill=(151,137,112),outline=INK)
        d.arc((x-w*.03,y-h*.10,x+w*.03,y+h*.005),180,360,fill=INK,width=3)


def draw_story_details(im,d,index,phase,scene):
    """Add large, legible story-specific ink illustrations to each scene."""
    w,h=im.size
    p=scene_description(scene)
    ink=INK
    # Only add a celestial object when the storyboard explicitly calls for it.
    # Generic suns, stars and cloud-like arcs made unrelated scenes look decorated.
    if contains_any(p, ("moon",)):
        d.ellipse((w*.78,h*.08,w*.88,h*.22),fill=(225,218,195),outline=ink,width=4)
    elif contains_any(p, ("sunrise","sunset","sunlit","sunlight")):
        d.ellipse((w*.08,h*.10,w*.17,h*.24),fill=(211,197,164),outline=ink,width=4)
    transport = scene_transport_kind(p)
    # Cloud contours are drawn only when the storyboard explicitly names clouds.
    if contains_any(p, ("cloud","clouds","overcast")):
        for j in range(2):
            bx=w*(.61+j*.055)+math.sin(phase+j)*w*.001
            by=h*(.25+j*.025)
            d.arc((bx,by,bx+w*.022,by+h*.014),190,345,fill=ink,width=2)
    if transport == "rail":
        y=h*.66; x=w*.60
        d.rectangle((x,y-h*.16,w*.94,y),fill=(105,108,100),outline=ink,width=4)
        for j in range(2):
            xx=x+w*(.025+j*.13)
            d.rectangle((xx,y-h*.12,xx+w*.08,y-h*.055),fill=(211,201,177),outline=ink,width=3)
        for xx in (x+w*.06,x+w*.25):
            d.ellipse((xx,y-h*.035,xx+w*.055,y+h*.045),fill=(63,65,60),outline=ink,width=4)
        d.line((w*.54,h*.76,w*.98,h*.76),fill=ink,width=3)
    elif transport == "air":
        x=w*(.69+math.sin(phase)*.006); y=h*.36
        d.polygon([(x,y),(x+w*.20,y-h*.018),(x+w*.12,y+h*.018),(x+w*.07,y+h*.012)],fill=(119,124,116),outline=ink)
        if "parachute" in p:
            px=w*.81; py=h*.18
            d.arc((px-w*.06,py-h*.045,px+w*.06,py+h*.055),180,360,fill=ink,width=4)
            d.line((px-w*.05,py,px,py+h*.14,px+w*.05,py),fill=ink,width=2)
    elif contains_any(p, ("prison","cell","alcatraz","bars","jail")):
        x,y=w*.72,h*.34
        d.rectangle((x,y,x+w*.19,h*.72),fill=(99,103,96),outline=ink,width=5)
        for j in range(5):
            xx=x+w*(.025+j*.035); d.line((xx,y,xx,h*.72),fill=(43,46,43),width=4)
        d.rectangle((x+w*.04,h*.56,x+w*.15,h*.70),fill=(174,163,139),outline=ink,width=3)
    elif contains_any(p, ("clock","watch","time","hour","minute")):
        x,y=w*.77,h*.42; r=min(w,h)*.105
        d.ellipse((x-r,y-r,x+r,y+r),fill=(220,211,190),outline=ink,width=5)
        for j in range(12):
            a=math.tau*j/12
            d.ellipse((x+math.sin(a)*r*.82-2,y-math.cos(a)*r*.82-2,x+math.sin(a)*r*.82+2,y-math.cos(a)*r*.82+2),fill=ink)
        a=phase*.05
        d.line((x,y,x+math.sin(a)*r*.55,y-math.cos(a)*r*.55),fill=ink,width=4)
        d.line((x,y,x+r*.48,y+r*.20),fill=ink,width=3)
    elif contains_any(p, ("museum","painting","artwork","gallery","portrait")):
        x,y=w*.70,h*.30
        d.rectangle((x,y,x+w*.20,y+h*.31),fill=(111,89,65),outline=ink,width=5)
        d.rectangle((x+w*.018,y+h*.025,x+w*.182,y+h*.285),fill=(211,198,170),outline=ink,width=3)
        d.arc((x+w*.055,y+h*.06,x+w*.15,y+h*.25),180,350,fill=(115,120,105),width=4)
    elif contains_any(p, ("telegraph","cable","wire","signal","message")):
        for x in (w*.68,w*.91):
            d.line((x,h*.28,x,h*.70),fill=ink,width=5)
            d.line((x-w*.025,h*.34,x+w*.025,h*.34),fill=ink,width=4)
        d.arc((w*.68,h*.29,w*.91,h*.49),180,360,fill=(78,82,75),width=3)
    elif contains_any(p, ("spacecraft","rocket","moon landing","lunar","astronaut")):
        x,y=w*.78,h*.39
        d.polygon([(x,y-h*.12),(x+w*.035,y-h*.04),(x+w*.035,y+h*.10),(x-w*.01,y+h*.10),(x-w*.01,y-h*.04)],fill=(193,187,169),outline=ink,width=4)
        d.polygon([(x-w*.01,y-h*.04),(x-w*.045,y+h*.04),(x-w*.01,y+h*.035)],fill=(147,139,120),outline=ink)
        d.polygon([(x+w*.035,y-h*.04),(x+w*.07,y+h*.04),(x+w*.035,y+h*.035)],fill=(147,139,120),outline=ink)
    elif contains_any(p, ("mine","mining","tunnel","underground","cave")):
        x,y=w*.70,h*.38
        d.arc((x,y-h*.13,x+w*.22,y+h*.20),180,360,fill=ink,width=6)
        d.rectangle((x,y,x+w*.22,h*.72),fill=(83,85,78),outline=ink,width=4)
        d.rectangle((x+w*.045,y+h*.10,x+w*.175,h*.72),fill=(48,51,48),outline=ink,width=3)
    elif contains_any(p, ("book","manuscript","letter","document","ledger","archive","library","paper")):
        x,y=w*.68,h*.49
        d.polygon([(x,y),(x+w*.17,y-h*.035),(x+w*.19,y+h*.15),(x+w*.02,y+h*.19)],fill=(220,207,176),outline=ink)
        for j in range(3):
            d.line((x+w*.03,y+h*(.035+j*.04),x+w*.15,y+h*(.005+j*.04)),fill=(119,108,88),width=2)
    elif contains_any(p, ("door","room","office","meeting","desk","council")):
        x,y=w*.75,h*.30
        d.rectangle((x,y,x+w*.16,h*.72),fill=(139,119,91),outline=ink,width=5)
        d.arc((x+w*.02,y-h*.06,x+w*.14,y+h*.13),180,360,fill=ink,width=4)
        d.ellipse((x+w*.13,h*.52,x+w*.145,h*.54),fill=(225,210,174),outline=ink)
    # Distinct, readable illustrated motifs for historical events that do not fit
    # the broad transport / archive categories above. Keep these symbolic and safe.
    if contains_any(p, ("molasses","flood","overflow","rising water","inundat")):
        # Layered wave bands and a small street-side tank make the event legible.
        for j in range(4):
            yy=h*(.57+j*.045)+math.sin(phase*1.4+j)*h*.006
            d.arc((w*.04,yy,w*.62,yy+h*.12),185,350,fill=(105,77,55),width=max(3,int(w*.003)))
        d.rectangle((w*.72,h*.34,w*.88,h*.60),fill=(125,111,91),outline=ink,width=5)
        d.arc((w*.72,h*.27,w*.88,h*.43),180,360,fill=ink,width=4)
    if contains_any(p, ("volcano","eruption","ash cloud","pompeii")):
        d.polygon([(w*.54,h*.69),(w*.68,h*.35),(w*.77,h*.48),(w*.87,h*.27),(w*.98,h*.69)],
                  fill=(112,108,96),outline=ink)
        d.ellipse((w*.68,h*.13,w*.91,h*.35),fill=(151,145,128),outline=ink,width=3)
        for j in range(5):
            xx=w*(.70+j*.045)
            d.ellipse((xx,h*(.20+(j%2)*.035),xx+w*.025,h*(.24+(j%2)*.035)),fill=(151,145,128))
    if contains_any(p, ("canal","lock gate","waterway","panama")):
        d.polygon([(w*.50,h*.38),(w*.68,h*.38),(w*.84,h*.76),(w*.35,h*.76)],
                  fill=(137,153,145),outline=ink)
        for xx in (.53,.76):
            d.line((w*xx,h*.35,w*xx,h*.72),fill=(83,86,79),width=6)
        d.line((w*.37,h*.58,w*.82,h*.58),fill=(83,86,79),width=4)
    if contains_any(p, ("telegraph","morse","telegram","transatlantic cable","signal")):
        for j in range(7):
            xx=w*(.10+j*.12)
            d.line((xx,h*.45,xx,h*.69),fill=ink,width=3)
            d.ellipse((xx-w*.008,h*.42,xx+w*.008,h*.46),fill=(154,137,105),outline=ink)
        d.arc((w*.10,h*.32,w*.82,h*.62),190,350,fill=(71,77,71),width=3)
    if contains_any(p, ("smog","fog","pollution","industrial haze","soot")):
        for j in range(5):
            yy=h*(.25+j*.075)+math.sin(phase+j)*h*.008
            d.arc((w*(.12+j*.035),yy,w*(.82-j*.025),yy+h*.12),180,350,
                  fill=(159,158,146),width=max(4,int(w*.006)))
        for j in range(3):
            xx=w*(.60+j*.09)
            d.rectangle((xx,h*.43,xx+w*.055,h*.70),fill=(116,116,105),outline=ink,width=3)
            d.rectangle((xx+w*.012,h*.30,xx+w*.027,h*.44),fill=(92,95,88),outline=ink,width=2)
    if contains_any(p, ("arctic","expedition","ice floe","polar","franklin")):
        for j in range(4):
            xx=w*(.52+j*.11); yy=h*(.57+(j%2)*.07)
            d.polygon([(xx,yy),(xx+w*.10,yy-h*.035),(xx+w*.18,yy),(xx+w*.11,yy+h*.035)],
                      fill=(206,208,195),outline=ink)
        d.line((w*.72,h*.18,w*.72,h*.55),fill=ink,width=4)
        d.polygon([(w*.72,h*.20),(w*.84,h*.40),(w*.72,h*.40)],fill=(208,201,180),outline=ink)
    if contains_any(p, ("library of alexandria","ancient library","scroll","papyrus")):
        for j in range(5):
            xx=w*(.56+j*.075)
            d.rectangle((xx,h*.35,xx+w*.052,h*.70),fill=(135,112,83),outline=ink,width=3)
            for k in range(3):
                yy=h*(.40+k*.085)
                d.line((xx+w*.009,yy,xx+w*.043,yy),fill=(218,205,177),width=3)
    if contains_any(p, ("earthquake","san francisco","collapsed building","rebuilding")):
        for j in range(3):
            xx=w*(.58+j*.12)
            d.polygon([(xx,h*.70),(xx,h*.43),(xx+w*.08,h*.38),(xx+w*.10,h*.70)],
                      fill=(157,148,128),outline=ink)
            d.line((xx+w*.025,h*.48,xx+w*.045,h*.54,xx+w*.035,h*.61),fill=ink,width=3)
    if contains_any(p, ("race to the south pole","south pole","antarctic race")):
        for j in range(3):
            xx=w*(.60+j*.10); yy=h*(.58+(j%2)*.035)
            d.line((xx,yy,xx,yy-h*.16),fill=ink,width=3)
            d.polygon([(xx,yy-h*.16),(xx+w*.065,yy-h*.12),(xx,yy-h*.08)],
                      fill=(170,150,121),outline=ink)
    # In close-up beats, give the story's named object a large, clean silhouette.
    # This is the focal subject; the recurring figure remains a small observer.
    if "close-up" in (scene.get("camera","") or "").lower():
        draw_primary_story_prop(d,w,h,story_prop_kind(p),phase)
    draw_fire_story_motifs(d,w,h,phase,scene)
    if contains_any(p, ("fire","flame","smoke","conflagration","burn","1666","pudding lane","bakery","firebreak")):
        if contains_any(p, ("oven","bakery","loaf","bread")):
            cx,cy=w*.76,h*.59
            d.rounded_rectangle((cx-w*.075,cy-h*.12,cx+w*.075,cy+h*.12),radius=10,
                                fill=(151,126,96),outline=ink,width=5)
            d.arc((cx-w*.045,cy-h*.09,cx+w*.045,cy+h*.08),180,360,fill=ink,width=4)
            d.rectangle((cx-w*.04,cy-h*.005,cx+w*.04,cy+h*.075),fill=(65,59,52),outline=ink,width=3)
            d.ellipse((cx-w*.016,cy+h*.025,cx+w*.016,cy+h*.065),fill=(171,119,76),outline=ink,width=2)
        elif contains_any(p, ("bucket",)):
            cx,cy=w*.76,h*.61
            d.polygon([(cx-w*.06,cy-h*.06),(cx+w*.06,cy-h*.06),
                       (cx+w*.045,cy+h*.12),(cx-w*.045,cy+h*.12)],
                      fill=(151,124,88),outline=ink)
            d.ellipse((cx-w*.06,cy-h*.075,cx+w*.06,cy-h*.025),fill=(187,174,145),outline=ink,width=3)
            d.arc((cx-w*.06,cy-h*.17,cx+w*.06,cy+h*.01),180,360,fill=ink,width=4)
        elif contains_any(p, ("map","firebreak")):
            cx,cy=w*.76,h*.53
            d.polygon([(cx-w*.13,cy-h*.10),(cx-w*.04,cy-h*.13),(cx+w*.13,cy-h*.09),
                       (cx+w*.12,cy+h*.12),(cx,cy+h*.09),(cx-w*.13,cy+h*.13)],
                      fill=(221,208,177),outline=ink)
            d.line((cx-w*.10,cy+h*.06,cx-w*.035,cy-h*.035,cx+w*.02,cy+h*.035,
                    cx+w*.09,cy-h*.055),fill=(143,75,59),width=4)
    if contains_any(p, ("street","city","market","crowd","harbour","port")):
        for j in range(4):
            x=w*(.03+j*.13); y=h*.69
            d.ellipse((x,y-h*.035,x+w*.025,y+h*.005),fill=(104,104,94),outline=ink,width=2)
            d.polygon([(x+w*.005,y),(x+w*.02,y),(x+w*.026,y+h*.09),(x,y+h*.09)],fill=(104,104,94),outline=ink)

_TEXTURE_CACHE = {}

def apply_house_texture(im,scene_index):
    """Reuse one subtle paper-grain overlay for every frame in a scene."""
    w,h=im.size
    key=(w,h,scene_index)
    overlay=_TEXTURE_CACHE.get(key)
    if overlay is None:
        overlay=Image.new("RGBA",(w,h),(0,0,0,0)); d=ImageDraw.Draw(overlay)
        rng=random.Random(scene_index+1701)
        for _ in range(max(700,w*h//90000)):
            x=rng.randrange(w); y=rng.randrange(h)
            d.point((x,y),fill=(38,34,27,rng.randrange(5,15)))
        for y in range(0,h,5):
            d.line((0,y,w,y),fill=(32,30,26,9),width=1)
        _TEXTURE_CACHE.clear()
        _TEXTURE_CACHE[key]=overlay
    im.paste(Image.alpha_composite(im.convert("RGBA"),overlay).convert("RGB"))

def character_scale(width,height,camera=""):
    """Return a frame-aware character scale with shot-specific framing."""
    camera=(camera or "").lower()
    scale=(height/720) if width/height<=1 else min(width/1280,height/720)
    if "wide silhouette" in camera:
        scale*=.82
    elif "wide establishing" in camera:
        scale*=.98
    elif "side-on tracking" in camera:
        scale*=1.05
    elif "overhead" in camera:
        scale*=.88
    elif "low-angle" in camera:
        scale*=1.18
    elif "interior" in camera:
        scale*=1.08
    # The recurring stickman must read clearly at 720p, not disappear into the
    # AI-painted environment. Keep the same proportions in every shot.
    return scale*1.16


def scene_composition(width,height,camera="",frame=0,total_frames=1):
    """Choose a readable subject scale and position for the semantic camera shot."""
    camera=(camera or "").lower()
    scale=character_scale(width,height,camera)
    x_fraction=.50
    y_fraction=.70
    if "close-up" in camera:
        # Keep the recurring hero legible even in prop-focused shots.
        scale*=.82
        x_fraction=.16
        y_fraction=.70
    elif "wide silhouette" in camera:
        x_fraction=.76
        y_fraction=.73
    elif "wide establishing" in camera:
        x_fraction=.28
        y_fraction=.73
    elif "side-on tracking" in camera:
        x_fraction=.18+.64*(frame/max(1,total_frames-1))
        y_fraction=.70
    elif "overhead" in camera:
        x_fraction=.54
        y_fraction=.72
    elif "low-angle" in camera:
        x_fraction=.52
        y_fraction=.64
    elif "interior" in camera:
        x_fraction=.50
        y_fraction=.70
    return scale,x_fraction,y_fraction


def camera_crop_box(width,height,camera="",frame=0,total_frames=1,scene_index=0):
    """Return a gentle per-frame crop with a deterministic scene-level framing variant."""
    camera=(camera or "").lower()
    progress=max(0.0,min(1.0,frame/max(1,total_frames-1)))
    zoom=1.0
    pan_x=0.0
    pan_y=0.0
    if "close-up" in camera:
        zoom=1.015+0.012*progress
    elif "wide establishing" in camera:
        zoom=1.0+0.035*progress
    elif "side-on tracking" in camera:
        zoom=1.025
        pan_x=-0.035+0.07*progress
    elif "overhead" in camera:
        zoom=1.018
        pan_x=0.012*math.sin(progress*math.pi*2)
        pan_y=-0.008*progress
    elif "low-angle" in camera:
        zoom=1.0+0.025*progress
        pan_y=-0.012*progress
    elif "interior" in camera:
        zoom=1.0+0.018*progress
    elif "wide silhouette" in camera:
        zoom=1.0+0.012*progress
    # A reused environment plate can still provide distinct coverage shots.
    # The deterministic scene-level offset changes framing, not image identity,
    # and therefore introduces no frame-to-frame jitter or flicker.
    variant=int(scene_index)%5
    pan_x += (variant-2)*.007
    pan_y += ((variant%3)-1)*.004
    zoom *= 1.0 + (variant%3)*.003
    crop_w=width/zoom
    crop_h=height/zoom
    center_x=width*(.5+pan_x)
    center_y=height*(.5+pan_y)
    left=max(0.0,min(width-crop_w,center_x-crop_w/2))
    top=max(0.0,min(height-crop_h,center_y-crop_h/2))
    return (int(round(left)),int(round(top)),
            int(round(left+crop_w)),int(round(top+crop_h)))


def blend_scene_transition(previous,current,frame,transition_frames=3):
    """Hard-cut scene changes so the recurring character never appears as a ghost duplicate."""
    # A full-frame dissolve blends the outgoing and incoming stick figures together.
    # The brief requires one stable character, so preserve the new scene frame intact.
    return current


def atmosphere_particles(scene,frame,total_frames,width,height):
    """Return deterministic, gently moving environmental particles for a story beat."""
    prompt=scene_description(scene)
    progress=max(0.0,frame/max(1,total_frames-1))
    rng=random.Random(int(scene.get("scene_index",0))+41)
    particles=[]
    if contains_any(prompt, ("snow","winter","ice","antarctic")):
        kind="snow"; count=22
    elif contains_any(prompt, ("rain","storm","wet")):
        kind="rain"; count=58
    else:
        # No default floating dust, steam puffs or decorative particles.
        return []
    for j in range(count):
        base_x=rng.random()*width
        base_y=rng.random()*height
        if kind=="rain":
            x=(base_x+progress*width*.16+j*17)%width
            y=(base_y+progress*height*.65+j*11)%height
        elif kind=="snow":
            x=(base_x+math.sin(progress*math.pi*2+j)*width*.018)%width
            y=(base_y+progress*height*.12+j*5)%height
        elif kind=="steam":
            x=(base_x+math.sin(progress*math.pi*2+j*.7)*width*.012)%width
            y=(base_y-progress*height*.09-j*2)%height
        else:
            x=(base_x+progress*width*(.025+j*.001))%width
            y=base_y+math.sin(progress*math.pi*2+j)*height*.012
        particles.append((kind,int(x),int(y)))
    return particles


def draw_atmosphere(draw,scene,frame,total_frames,width,height):
    """Draw restrained motion accents without adding expensive render dependencies."""
    for kind,x,y in atmosphere_particles(scene,frame,total_frames,width,height):
        if kind=="rain":
            draw.line((x,y,x-width*.006,y+height*.018),fill=(111,121,116),width=max(1,int(width*.0015)))
        elif kind=="snow":
            radius=max(2,int(width*.0025))
            draw.ellipse((x-radius,y-radius,x+radius,y+radius),fill=(239,235,220))
        elif kind=="steam":
            radius=max(3,int(width*.006))
            draw.ellipse((x-radius,y-radius*.35,x+radius,y+radius*.35),fill=(194,190,174))
        else:
            draw.ellipse((x,y,x+width*.009,y+height*.0035),fill=(205,198,178))



def cloudflare_ai_configured():
    """AI backgrounds are strictly opt-in; no external request occurs without both secrets."""
    return bool(os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip() and
                os.getenv("CLOUDFLARE_API_TOKEN", "").strip())


def _background_environment_text(value):
    """Keep AI background plates empty by removing character/action clauses."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = re.split(r"\b(?:No named people|Visual safety:)\b", text, maxsplit=1, flags=re.I)[0]
    text = re.sub(
        r";\s*(?:one|two|three|several|many)\s+(?:generic\s+)?(?:stick\s+)?(?:figures?|people|characters?)[^.;]*",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r",?\s*(?:one|two|three|several|many)\s+(?:generic\s+)?(?:stick\s+)?(?:figures?|people|characters?)[^.;]*",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r";?\s*(?:the\s+)?figure\s+(?:slowly|carefully|quietly|takes|leans|stands|looks|turns|studies|moves|walks)[^.;]*",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"\bwith\s+(?:fleeing\s+|gathered\s+|watching\s+|running\s+|walking\s+)?(?:families|people|crowds|men|women|children|soldiers|workers|visitors)\b",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"\b(?:families|people|crowds|men|women|children|soldiers|workers|visitors|inhabitants|figures|characters)\b",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(r"\b(?:crowded|busy|bustling|populated)\b", "quiet empty", text, flags=re.I)
    text = re.sub(r"\s*,\s*,", ",", text)
    text = re.sub(r"\s*;\s*;", ";", text)
    text = re.sub(r"\s+(?:and|with)\s*$", "", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip(" ,;.")
    return text or "an empty story-specific environment"


def cloudflare_background_prompt(scene, aspect_ratio):
    """Build a compact, story-specific, unpopulated painterly environment prompt."""
    scene = scene or {}
    raw_description = str(scene.get("visual", "")).strip() or scene_description(scene)
    scene_number = int(scene.get("scene_index", 0)) + 1
    context = (str(scene.get("title", "")) + " " + raw_description).lower()
    london_fire = contains_any(context, (
        "great fire of london", "london", "1666", "pudding lane", "thames"
    ))
    description = _background_environment_text(raw_description)
    if london_fire:
        description = re.sub(
            r"\bLondon\s+(lane|street|rooftops|riverbank)\b",
            r"English \1",
            description,
            flags=re.I,
        )
        description = re.sub(r"\bLondon\b", "English city", description, flags=re.I)
        description = re.sub(r"\b1666 English city\b", "English city in 1666", description, flags=re.I)
        description = re.sub(r"\ba English city\b", "an English city", description, flags=re.I)
        description = re.sub(r"\bin English city\b", "in an English city", description, flags=re.I)
        description = re.sub(r"\bThames riverbank\b", "historic riverbank", description, flags=re.I)
        description = re.sub(r"\bThames\b", "river", description, flags=re.I)

    prefix = (
        "Create one hand-inked 2D watercolor and gouache background plate, aspect ratio "
        + str(aspect_ratio) + ". Storyboard scene " + str(scene_number) + ". "
        "Show only this exact empty location and its environmental details: "
    )
    historical_rule = (
        "Use an anonymous 17th-century English cityscape in 1666: low timber-framed houses, "
        "narrow lanes, brick chimneys and modest period church spires; no recognizable landmark "
        "towers, modern transport, road markings or signage. "
        if london_fire else
        "Use architecture and objects accurate to the stated place and historical period. "
    )
    suffix = (
        ". The unique scene setting overrides the shared story title. "
        "Follow the location literally: bakery means an enclosed oven room; river/boats means open water, "
        "riverbank and boats; street/lane means an exterior timber-framed street; aftermath/rebuilding "
        "means charred ruins, stone foundations and masons. Never substitute another location or "
        "reuse the previous scene's composition. "
        + historical_rule +
        "Painterly watercolor and gouache washes, visible brush texture, rough irregular black ink "
        "contours, layered foreground and background, atmospheric depth, muted parchment, tan, sage, "
        "brick-red and navy colours, paper grain and subtle vignette. Never flat vector polygons. "
        "EMPTY ENVIRONMENT PLATE: no human beings at all, no people, no crowds, no human silhouettes, "
        "no statues, no portraits, no faces, no figures, no characters. The recurring stickman is "
        "composited separately; do not draw any person or character in this background. "
        "No signs, no signboards, no posters, no placards, no banners, no pictograms, no icons, "
        "no symbols, no floating circles, no arrows, no emojis, no emoticons, no stickers, "
        "no speech bubbles, no street signs, no writing, no letters, no numerals, no captions, "
        "no logos and no watermark. No photorealism, 3D, anime or glossy gradients."
    )
    max_prompt_length = 1900
    available = max(0, max_prompt_length - len(prefix) - len(suffix))
    original_description = description
    description = description[:available].rstrip()
    if len(description) < len(original_description) and " " in description:
        description = description.rsplit(" ", 1)[0]
    return prefix + description + suffix

def cloudflare_quota_exhausted(error):
    """Detect a hard daily/free-tier quota response so later scenes do not repeat doomed calls."""
    message = str(error or "").lower()
    return "http 429" in message and any(
        marker in message for marker in ("daily free allocation", "neurons", "quota exhausted")
    )


def _multipart_form_data(fields):
    """Encode small text fields for Cloudflare FLUX.2's multipart REST endpoint."""
    boundary = "----StickmanStudio" + format(random.getrandbits(64), "016x")
    chunks = []
    for name, value in fields.items():
        chunks.append(
            (f"--{boundary}\r\n"
             f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
             f"{value}\r\n").encode("utf-8")
        )
    chunks.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(chunks), boundary


def generate_cloudflare_background(scene, project, destination):
    """Generate one story-specific FLUX.2 Klein 4B environment plate.

    The render loop caches plates by the story setting and narrative phase, so
    coverage shots can reuse one coherent painted location with different camera
    framing and character action. A per-video cap prevents accidental quota
    exhaustion; no paid fallback is enabled.
    """
    if not cloudflare_ai_configured():
        return None
    account = os.environ["CLOUDFLARE_ACCOUNT_ID"].strip()
    token = os.environ["CLOUDFLARE_API_TOKEN"].strip()
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/black-forest-labs/flux-2-klein-4b"
    width, height = cloudflare_background_dimensions(project.get("aspect_ratio", "16:9"), project.get("duration_seconds", 0))
    fields = {
        "prompt": cloudflare_background_prompt(scene, project.get("aspect_ratio", "16:9")),
        "width": width,
        "height": height,
    }
    body, boundary = _multipart_form_data(fields)
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"Cloudflare AI rejected the background request (HTTP {exc.code}): "
            + (detail[:600] or str(exc.reason))
        ) from exc
    encoded = (result.get("result") or {}).get("image") or result.get("image")
    if not encoded:
        raise RuntimeError("Cloudflare AI returned no image payload")
    raw = base64.b64decode(encoded, validate=True)
    output_width, output_height = dimensions(project.get("aspect_ratio", "16:9"))
    with Image.open(BytesIO(raw)) as source:
        plate = ImageOps.fit(
            source.convert("RGB"),
            (output_width, output_height),
            method=Image.Resampling.LANCZOS,
        )
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        plate.save(destination, format="JPEG", quality=92, optimize=True)
    return str(destination)



def _sheet_ink_line(draw, points, width, rng, color=INK):
    """Draw a stable double-pass ink stroke with slight hand-made edge variation."""
    points = [(int(x), int(y)) for x, y in points]
    if len(points) < 2:
        return
    draw.line(points, fill=color, width=max(2, int(width)), joint="curve")
    for _ in range(2):
        jittered = [
            (int(x + rng.uniform(-1.8, 1.8)), int(y + rng.uniform(-1.8, 1.8)))
            for x, y in points
        ]
        draw.line(jittered, fill=(54, 52, 46), width=max(1, int(width * .24)), joint="curve")


def _sheet_draw_head(draw, cx, cy, radius, view, expression, rng):
    """Draw one view or expression of the same round-headed stick character."""
    view = str(view or "front").lower()
    if view == "side":
        bounds = (cx-radius*.76, cy-radius, cx+radius*.76, cy+radius)
    else:
        bounds = (cx-radius, cy-radius, cx+radius, cy+radius)
    draw.ellipse(bounds, fill=(246, 242, 229), outline=INK, width=max(4, int(radius*.13)))

    if view == "back":
        for points in (
            [(cx-radius*.72,cy-radius*.36),(cx-radius*.42,cy-radius*.88),(cx-radius*.08,cy-radius*.76)],
            [(cx-radius*.38,cy-radius*.84),(cx,cy-radius*1.02),(cx+radius*.34,cy-radius*.76)],
            [(cx+radius*.12,cy-radius*.78),(cx+radius*.72,cy-radius*.44),(cx+radius*.54,cy-radius*.08)],
        ):
            _sheet_ink_line(draw, points, max(3,int(radius*.09)), rng)
        return

    if view == "side":
        eye_x = cx + radius*.28
        eye_y = cy - radius*.12
        draw.ellipse((eye_x-radius*.12,eye_y-radius*.16,eye_x+radius*.12,eye_y+radius*.16), fill=INK)
        draw.arc((cx+radius*.16,cy+radius*.10,cx+radius*.62,cy+radius*.42), 8, 155, fill=INK, width=max(2,int(radius*.07)))
    else:
        eye_offset = radius*.34
        left_eye = (cx-eye_offset,cy-radius*.10)
        right_eye = (cx+eye_offset,cy-radius*.10)
        if view == "three-quarter":
            draw.ellipse((left_eye[0]-radius*.12,left_eye[1]-radius*.16,left_eye[0]+radius*.12,left_eye[1]+radius*.16),fill=INK)
            draw.ellipse((right_eye[0]-radius*.09,right_eye[1]-radius*.15,right_eye[0]+radius*.09,right_eye[1]+radius*.15),fill=INK)
        else:
            for ex,ey in (left_eye,right_eye):
                draw.ellipse((ex-radius*.12,ey-radius*.16,ex+radius*.12,ey+radius*.16),fill=INK)

        if expression == "surprised":
            for ex in (cx-radius*.40,cx+radius*.13):
                draw.arc((ex,cy-radius*.55,ex+radius*.30,cy-radius*.23),190,350,fill=INK,width=max(3,int(radius*.07)))
            draw.ellipse((cx-radius*.13,cy+radius*.18,cx+radius*.13,cy+radius*.56),outline=INK,width=max(3,int(radius*.07)))
        elif expression == "concerned":
            _sheet_ink_line(draw,[(cx-radius*.52,cy-radius*.28),(cx-radius*.20,cy-radius*.42)],max(3,int(radius*.07)),rng)
            _sheet_ink_line(draw,[(cx+radius*.20,cy-radius*.42),(cx+radius*.52,cy-radius*.28)],max(3,int(radius*.07)),rng)
            draw.arc((cx-radius*.18,cy+radius*.20,cx+radius*.18,cy+radius*.54),195,345,fill=INK,width=max(3,int(radius*.06)))
        elif expression == "weary":
            _sheet_ink_line(draw,[(cx-radius*.52,cy-radius*.22),(cx-radius*.20,cy-radius*.18)],max(3,int(radius*.07)),rng)
            _sheet_ink_line(draw,[(cx+radius*.20,cy-radius*.18),(cx+radius*.52,cy-radius*.22)],max(3,int(radius*.07)),rng)
            _sheet_ink_line(draw,[(cx-radius*.17,cy+radius*.34),(cx+radius*.17,cy+radius*.34)],max(3,int(radius*.06)),rng)
        elif expression == "resolved":
            _sheet_ink_line(draw,[(cx-radius*.52,cy-radius*.36),(cx-radius*.20,cy-radius*.25)],max(3,int(radius*.07)),rng)
            _sheet_ink_line(draw,[(cx+radius*.20,cy-radius*.25),(cx+radius*.52,cy-radius*.36)],max(3,int(radius*.07)),rng)
            _sheet_ink_line(draw,[(cx-radius*.17,cy+radius*.34),(cx+radius*.17,cy+radius*.34)],max(3,int(radius*.07)),rng)
        else:
            draw.arc((cx-radius*.18,cy+radius*.18,cx+radius*.18,cy+radius*.48),10,170,fill=INK,width=max(3,int(radius*.06)))
        if expression == "neutral":
            draw.arc((cx-radius*.58,cy-radius*.54,cx-radius*.10,cy-radius*.23),195,340,fill=INK,width=max(3,int(radius*.06)))
            draw.arc((cx+radius*.10,cy-radius*.54,cx+radius*.58,cy-radius*.23),200,345,fill=INK,width=max(3,int(radius*.06)))

    _sheet_ink_line(draw,[(cx-radius*.58,cy-radius*.73),(cx-radius*.30,cy-radius*1.05),
                          (cx-radius*.02,cy-radius*.86),(cx+radius*.22,cy-radius*1.04)],
                    max(3,int(radius*.07)),rng)


def _sheet_draw_figure(draw, cx, top, scale, view, expression, pose, rng, scarf):
    """Draw a full-body character pose with the same open stick anatomy as the video."""
    pose = str(pose or "standing").lower()
    view = "back" if pose == "turning away" else str(view or "front").lower()
    head_cy = top + 44*scale
    radius = 38*scale
    _sheet_draw_head(draw,cx,head_cy,radius,view,expression,rng)

    neck=(cx,head_cy+radius-1*scale)
    shoulder_y=top+112*scale
    waist_y=top+218*scale
    if pose == "sitting":
        waist_y=top+198*scale
    shoulder_l=(cx-4*scale,shoulder_y)
    shoulder_r=(cx+4*scale,shoulder_y)
    hip=(cx,waist_y)
    _sheet_ink_line(draw,[neck,hip],max(4,int(5*scale)),rng)

    scarf_y=neck[1]+2*scale
    draw.polygon([(cx-11*scale,scarf_y),(cx+11*scale,scarf_y),
                  (cx+6*scale,scarf_y+12*scale),(cx-6*scale,scarf_y+12*scale)],
                 fill=scarf,outline=INK)
    _sheet_ink_line(draw,[(cx+3*scale,scarf_y+8*scale),
                          (cx+13*scale,scarf_y+27*scale)],max(2,int(4*scale)),rng,scarf)
    _sheet_ink_line(draw,[(cx+2*scale,top+135*scale),(cx-8*scale,waist_y-7*scale)],
                    max(2,int(3*scale)),rng,scarf)

    if pose == "walking":
        elbows=[(cx-42*scale,shoulder_y+28*scale),(cx+42*scale,shoulder_y+58*scale)]
        hands=[(cx-62*scale,shoulder_y+72*scale),(cx+60*scale,shoulder_y+18*scale)]
        knees=[(cx-31*scale,waist_y+62*scale),(cx+36*scale,waist_y+86*scale)]
        feet=[(cx-78*scale,waist_y+142*scale),(cx+76*scale,waist_y+137*scale)]
    elif pose == "sitting":
        elbows=[(cx-38*scale,shoulder_y+55*scale),(cx+38*scale,shoulder_y+55*scale)]
        hands=[(cx-30*scale,waist_y+48*scale),(cx+30*scale,waist_y+48*scale)]
        knees=[(cx-48*scale,waist_y+78*scale),(cx+48*scale,waist_y+78*scale)]
        feet=[(cx-82*scale,waist_y+78*scale),(cx+82*scale,waist_y+78*scale)]
    elif pose == "looking up":
        elbows=[(cx-40*scale,shoulder_y+52*scale),(cx+34*scale,shoulder_y-6*scale)]
        hands=[(cx-50*scale,shoulder_y+78*scale),(cx+54*scale,shoulder_y-24*scale)]
        knees=[(cx-22*scale,waist_y+74*scale),(cx+22*scale,waist_y+74*scale)]
        feet=[(cx-35*scale,waist_y+146*scale),(cx+35*scale,waist_y+146*scale)]
    elif pose == "turning away":
        elbows=[(cx-38*scale,shoulder_y+44*scale),(cx+38*scale,shoulder_y+44*scale)]
        hands=[(cx-54*scale,shoulder_y+82*scale),(cx+54*scale,shoulder_y+82*scale)]
        knees=[(cx-23*scale,waist_y+72*scale),(cx+23*scale,waist_y+72*scale)]
        feet=[(cx-38*scale,waist_y+146*scale),(cx+38*scale,waist_y+146*scale)]
    else:
        elbows=[(cx-42*scale,shoulder_y+54*scale),(cx+42*scale,shoulder_y+54*scale)]
        hands=[(cx-50*scale,waist_y-6*scale),(cx+50*scale,waist_y-6*scale)]
        knees=[(cx-22*scale,waist_y+72*scale),(cx+22*scale,waist_y+72*scale)]
        feet=[(cx-36*scale,waist_y+146*scale),(cx+36*scale,waist_y+146*scale)]

    if view == "side":
        shoulder_l=(cx-1*scale,shoulder_y)
        shoulder_r=(cx+1*scale,shoulder_y)
        elbows=[(cx-13*scale,shoulder_y+48*scale),(cx+24*scale,shoulder_y+58*scale)]
        hands=[(cx-12*scale,waist_y-2*scale),(cx+28*scale,waist_y+3*scale)]
        knees=[(cx-8*scale,waist_y+72*scale),(cx+12*scale,waist_y+72*scale)]
        feet=[(cx-10*scale,waist_y+146*scale),(cx+24*scale,waist_y+146*scale)]

    for shoulder,elbow,hand in ((shoulder_l,elbows[0],hands[0]),(shoulder_r,elbows[1],hands[1])):
        _sheet_ink_line(draw,[shoulder,elbow,hand],max(4,int(5*scale)),rng)
        rr=max(3,int(3*scale))
        draw.ellipse((elbow[0]-rr,elbow[1]-rr,elbow[0]+rr,elbow[1]+rr),fill=INK)
    for hip_x,knee,foot in ((cx-3*scale,knees[0],feet[0]),(cx+3*scale,knees[1],feet[1])):
        _sheet_ink_line(draw,[(hip_x,waist_y),knee,foot],max(4,int(5*scale)),rng)
        rr=max(3,int(3*scale))
        draw.ellipse((knee[0]-rr,knee[1]-rr,knee[0]+rr,knee[1]+rr),fill=INK)
        _sheet_ink_line(draw,[foot,(foot[0]+17*scale,foot[1])],max(4,int(6*scale)),rng)


def render_character_sheet(project, destination):
    """Create one real 4-view / 5-expression / 5-pose character reference image."""
    width,height=2400,1650
    image=Image.new("RGB",(width,height),(237,232,218))
    draw=ImageDraw.Draw(image)
    lead=project.get("lead_character","Narrator")
    hex_color=project.get("characters",{}).get(lead,{}).get("color","#34465a")
    try:
        scarf=tuple(int(hex_color[i:i+2],16) for i in (1,3,5))
    except (TypeError,ValueError):
        scarf=(52,70,90)
    rng=random.Random(20261202)
    title_font=font(42,True)
    row_font=font(27,True)
    label_font=font(22,True)
    draw.text((58,24),"STICKMAN CHARACTER REFERENCE",font=title_font,fill=INK)
    draw.text((60,94),"FOUR CONSISTENT VIEWS",font=row_font,fill=(76,73,65))
    draw.text((60,625),"FIVE EXPRESSIONS",font=row_font,fill=(76,73,65))
    draw.text((60,1045),"FIVE STORY-READY POSES",font=row_font,fill=(76,73,65))

    view_specs=[("FRONT","front"),("THREE-QUARTER","three-quarter"),("SIDE","side"),("BACK","back")]
    view_cell=600
    for index,(label,view) in enumerate(view_specs):
        x0=index*view_cell
        draw.rectangle((x0+20,130,x0+view_cell-20,600),outline=(181,173,157),width=2)
        _sheet_draw_figure(draw,x0+view_cell/2,165,.95,view,"neutral","standing",rng,scarf)
        draw.text((x0+view_cell/2,555),label,font=label_font,fill=INK,anchor="mm")

    expressions=[
        ("NEUTRAL","neutral"),("CONCERNED","concerned"),("SURPRISED","surprised"),
        ("WEARY","weary"),("RESOLVED","resolved")
    ]
    expr_cell=480
    for index,(label,expression) in enumerate(expressions):
        x0=index*expr_cell
        draw.rectangle((x0+12,665,x0+expr_cell-12,1008),outline=(181,173,157),width=2)
        _sheet_draw_head(draw,x0+expr_cell/2,800,55,"front",expression,rng)
        draw.text((x0+expr_cell/2,958),label,font=label_font,fill=INK,anchor="mm")

    poses=[
        ("STANDING","standing"),("WALKING","walking"),("SITTING","sitting"),
        ("LOOKING UP","looking up"),("TURNING AWAY","turning away")
    ]
    for index,(label,pose) in enumerate(poses):
        x0=index*expr_cell
        draw.rectangle((x0+12,1080,x0+expr_cell-12,1608),outline=(181,173,157),width=2)
        view="back" if pose=="turning away" else "front"
        _sheet_draw_figure(draw,x0+expr_cell/2,1115,.84,view,"neutral",pose,rng,scarf)
        draw.text((x0+expr_cell/2,1558),label,font=label_font,fill=INK,anchor="mm")

    apply_house_texture(image, 4242)
    destination=Path(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    image.save(destination,format="PNG",optimize=True)
    return str(destination)


def draw_frame(scene,project,frame,total_frames,out):
    # Draw above delivery resolution, then downsample once with Lanczos. This
    # smooths the hand-inked linework and small facial details without changing
    # the exported frame size or asking the free CPU worker for a GPU.
    output_w,output_h=dimensions(project.get("aspect_ratio","16:9"))
    render_scale=1.5
    w,h=int(round(output_w*render_scale)),int(round(output_h*render_scale))
    im=Image.new("RGB",(w,h),PAPER); d=ImageDraw.Draw(im)
    phase=2*math.pi*frame/max(1,total_frames)
    camera=(scene.get("camera","") or "").lower()
    closeup="close-up" in camera
    ai_background = scene.get("ai_background_path")
    if ai_background and Path(ai_background).is_file():
        try:
            with Image.open(ai_background) as plate:
                plate = ImageOps.fit(plate.convert("RGB"), (w, h), method=Image.Resampling.LANCZOS)
                im.paste(plate)
            d = ImageDraw.Draw(im)
        except (OSError, ValueError):
            scene.pop("ai_background_path", None)
            draw_background(im,d,int(scene.get("scene_index",0)),phase,scene,closeup=closeup)
    else:
        draw_background(im,d,int(scene.get("scene_index",0)),phase,scene,closeup=closeup)
    # AI environment plates already contain the scene's architecture and props.
    # Do not paint a second layer of symbolic objects over the generated artwork.
    if not (ai_background and Path(ai_background).is_file()):
        if closeup:
            draw_primary_story_prop(d,w,h,story_prop_kind(scene_description(scene)),phase)
        else:
            draw_story_details(im,d,int(scene.get("scene_index",0)),phase,scene)
    prompt=scene_description(scene)
    draw_atmosphere(d,scene,frame,total_frames,w,h)
    # Framing follows the output orientation and the semantic shot selected
    # by the storyboard engine; portrait figures stay readable without clipping.
    scale,x_fraction,y_fraction=scene_composition(w,h,camera,frame,total_frames)
    names=scene.get("characters",["Narrator"])
    positions=[x_fraction] if len(names)==1 else ([.30,.52,.74] if w/h>1 else [.36,.66,.50])
    action=scene.get("action","idle")
    # A natural walking cadence is several steps per four-second shot;
    # the background and camera retain their slower independent phase.
    character_phase=2*math.pi*frame/FPS*1.45
    for j,name in enumerate(names[:3]):
        drift=math.sin(phase*2+j)*w*.004
        if action=="walk" and len(names)==1:
            positions[j]=.20+.60*(frame/max(1,total_frames-1))
        x=int(w*positions[j]+drift); y=int(h*y_fraction)
        color=project.get("characters",{}).get(name,{}).get("color","#34465a")
        rgb=tuple(int(color[k:k+2],16) for k in (1,3,5))
        # A soft, restrained ground shadow anchors the figure to the illustrated set.
        foot_y=y+174*scale
        shadow_w=46*scale
        d.ellipse((x-shadow_w,foot_y-5*scale,x+shadow_w,foot_y+7*scale),
                  fill=(126,119,102))
        draw_person(d,x,y,scale,rgb,character_phase+j,int(scene.get("scene_index",0))%3,name,action,scene.get("expression","neutral"))
    apply_house_texture(im,int(scene.get("scene_index",0)))
    # The brief prohibits burned-in titles, captions and subtitles.
    vign=Image.new("L",(w,h),0); vd=ImageDraw.Draw(vign)
    vd.ellipse((-w*.12,-h*.12,w*1.12,h*1.12),fill=230)
    vign=vign.filter(ImageFilter.GaussianBlur(max(10,int(w*.07))))
    dark=Image.new("RGB",(w,h),(15,16,15)); im=Image.composite(im,dark,vign)
    # A restrained crop animation gives each semantic shot camera movement
    # without changing the requested output dimensions or requiring 3D/GPU tools.
    crop=camera_crop_box(w,h,camera,frame,total_frames,int(scene.get("scene_index",0)))
    im=im.crop(crop).resize((w,h),Image.Resampling.LANCZOS)
    # Keep the public video dimensions unchanged; only the drawing pass is larger.
    im=im.resize((output_w,output_h),Image.Resampling.LANCZOS)
    im.save(out,quality=94)
def ambience_profile(scene):
    """Choose a restrained sound-bed profile from the illustrated environment."""
    prompt=(str(scene.get("visual",""))+" "+str(scene.get("title",""))+" "+str(scene.get("visual_prompt",""))).lower()
    if contains_any(prompt, ("rain","storm","wet")): return (640,92,.62)
    if contains_any(prompt, ("sea","ocean","ship","harbour","port")): return (430,54,.72)
    if contains_any(prompt, ("wind","desert","snow","mountain","antarctic")): return (360,66,.58)
    if contains_any(prompt, ("machine","factory","engine","train","clock","workshop")): return (250,78,.42)
    if contains_any(prompt, ("library","archive","room","office","court","interior")): return (105,38,.25)
    if contains_any(prompt, ("market","street","crowd","city")): return (185,120,.30)
    return (125,46,.30)


def synthesize_ambience(scene,destination,duration):
    """Create a softly shaped, non-musical ambient bed using only Python's standard library."""
    amp,freq,noise_mix=ambience_profile(scene)
    rate=24000; count=max(1,int(rate*duration)); rng=random.Random(scene.get("scene_index",0)+701)
    samples=array("h")
    fade=min(.32,max(.04,duration*.12))
    for i in range(count):
        t=i/rate
        # Slow amplitude movement avoids a flat synthetic drone.
        swell=.78+.22*math.sin(2*math.pi*.11*t+0.4)
        low=math.sin(2*math.pi*freq*t)*amp*.34
        undertone=math.sin(2*math.pi*(freq*.47)*t+0.7)*amp*.12
        noise=rng.uniform(-1,1)*amp*noise_mix
        fade_in=min(1.0,t/fade)
        fade_out=min(1.0,max(0.0,(duration-t)/fade))
        envelope=min(fade_in,fade_out)*swell
        sample=(low+undertone+noise)*envelope
        samples.append(int(max(-32767,min(32767,sample))))
    with wave.open(str(destination),"wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(rate); wf.writeframes(samples.tobytes())

def synthesize_voice(text,destination,ffmpeg,rate="+15%"):
    edge=shutil.which("edge-tts")
    if edge:
        mp3=destination.with_suffix(".mp3")
        try:
            run([edge,"--voice","en-US-GuyNeural","--rate",rate,"--text",text,"--write-media",str(mp3)])
            run([ffmpeg,"-y","-loglevel","error","-i",str(mp3),"-ar","24000","-ac","1",str(destination)])
            return f"Microsoft neural en-US-GuyNeural ({rate})"
        except Exception:
            pass
    tts=shutil.which("espeak-ng") or shutil.which("espeak")
    if not tts: raise RuntimeError("No TTS engine available. Check cloud network access for Edge TTS.")
    run([tts,"-s","150","-v","en-us","-w",str(destination),text])
    return "eSpeak fallback (robotic; neural voice unavailable)"


def _audio_seconds(path):
    with wave.open(str(path),"rb") as audio:
        return audio.getnframes()/float(audio.getframerate())


def _prepare_scene_voice(text,destination,scene_dir,ffmpeg,clip_duration,scene_index):
    """Fit one neural narration beat to its exact clip without letting an outlier abort a long film."""
    engine=synthesize_voice(text,destination,ffmpeg,rate="+15%")
    speech_seconds=_audio_seconds(destination)
    target=max(0.25,clip_duration-0.08)
    if speech_seconds > target:
        tempo=speech_seconds/target
        if tempo > 1.55:
            # Long, multisyllabic source beats can outlast four seconds even when
            # they contain the required 9–10 words. Retry only those outliers with
            # a faster neural delivery before using time-stretching.
            faster=scene_dir/f"voice_fast_{scene_index:03d}.wav"
            engine=synthesize_voice(text,faster,ffmpeg,rate="+35%")
            destination=faster
            speech_seconds=_audio_seconds(destination)
            tempo=speech_seconds/target
        if speech_seconds > target:
            if tempo > 1.55:
                raise RuntimeError(
                    f"Scene {scene_index+1} narration remains too long after adaptive neural pacing; "
                    "shorten the source beat while preserving its researched meaning."
                )
            fitted=scene_dir/f"voice_fitted_{scene_index:03d}.wav"
            run([ffmpeg,"-y","-loglevel","error","-i",str(destination),
                 "-af",f"atempo={tempo:.4f}","-t",f"{clip_duration-0.04:.3f}",
                 "-ar","24000","-ac","1",str(fitted)])
            destination=fitted
            speech_seconds=_audio_seconds(destination)
    return destination,speech_seconds,engine
def background_cache_key(scene, granularity="phase"):
    """Group coverage shots by a researched setting and one of four broad story phases."""
    visual = re.sub(r"\s+", " ", str((scene or {}).get("visual", ""))).strip()
    match = re.match(
        r"^(.*?),\s*(context|preparation|journey|discovery|decision|turning point|aftermath|legacy)\s+in the story\b",
        visual,
        flags=re.I,
    )
    if match:
        setting = match.group(1).strip().casefold()
        stage = match.group(2).strip().casefold()
        if granularity == "setting":
            return (setting,)
        phase = {
            "context": "setup",
            "preparation": "setup",
            "journey": "development",
            "discovery": "development",
            "decision": "turning",
            "turning point": "turning",
            "aftermath": "resolution",
            "legacy": "resolution",
        }.get(stage, stage)
        return (setting, phase)
    # Custom storyboards may not use the research engine's stage grammar. In that
    # case, reuse only exact normalized environment descriptions, never across
    # unrelated settings.
    return ("custom", _background_environment_text(visual).casefold())


def choose_background_cache_granularity(scenes):
    """Fall back from phase-level to location-level reuse before exceeding free quota."""
    phase_keys = {background_cache_key(scene, "phase") for scene in (scenes or [])}
    return "setting" if len(phase_keys) > MAX_UNIQUE_BACKGROUND_PLATES else "phase"


def assign_scene_background(scene, project, scene_dir, cache, state):
    """Attach an AI-painted background, reusing a matching location/phase plate."""
    provider = "Cloudflare Workers AI FLUX.2 Klein 4B"
    scene_index = int(scene.get("scene_index", 0))
    scene["background_generation"] = {"provider": provider, "status": "fallback"}

    if not cloudflare_ai_configured():
        scene["background_generation"]["error"] = "Cloudflare credentials are not configured."
        return

    key = background_cache_key(scene, state.get("cache_granularity", "phase"))
    if key in cache:
        generated, source_scene_index = cache[key]
        scene["ai_background_path"] = generated
        scene["background_generation"] = {
            "provider": provider,
            "status": "generated",
            "reused": True,
            "source_scene_index": source_scene_index,
        }
        return

    if key in state["failed_keys"]:
        scene["background_generation"]["error"] = state["failed_keys"][key]
        return
    if state["quota_exhausted"]:
        scene["background_generation"]["error"] = (
            "Cloudflare's daily free AI quota was exhausted earlier in this render; "
            "procedural fallback used."
        )
        return
    if state["unique_generated_plates"] >= MAX_UNIQUE_BACKGROUND_PLATES:
        error = (
            f"Per-video free-quota safety cap reached ({MAX_UNIQUE_BACKGROUND_PLATES} unique "
            "background plates); procedural fallback used."
        )
        state["failed_keys"][key] = error
        scene["background_generation"]["error"] = error
        return

    destination = scene_dir / f"ai_background_{scene_index:03d}.jpg"
    try:
        generated = generate_cloudflare_background(scene, project, destination)
        if not generated:
            error = "No background image was returned; procedural fallback used."
            state["failed_keys"][key] = error
            scene["background_generation"]["error"] = error
            return
        cache[key] = (generated, scene_index)
        state["unique_generated_plates"] += 1
        scene["ai_background_path"] = generated
        scene["background_generation"] = {
            "provider": provider,
            "status": "generated",
            "reused": False,
            "source_scene_index": scene_index,
        }
    except Exception as exc:
        error = str(exc)[:240]
        state["failed_keys"][key] = error
        scene["ai_background_error"] = error
        scene["background_generation"]["error"] = error
        if cloudflare_quota_exhausted(exc):
            state["quota_exhausted"] = True


def background_generation_summary(scenes, configured):
    """Return truthful, non-secret per-scene status for optional AI background generation."""
    results = []
    for index, scene in enumerate(scenes or []):
        generation = scene.get("background_generation") or {}
        status = generation.get("status", "fallback")
        item = {"scene_index": index, "status": status}
        if generation.get("reused"):
            item["reused"] = True
        if generation.get("source_scene_index") is not None:
            item["source_scene_index"] = generation["source_scene_index"]
        if generation.get("error"):
            item["error"] = str(generation["error"])[:240]
        results.append(item)
    generated = sum(1 for item in results if item["status"] == "generated")
    reused = sum(1 for item in results if item.get("reused"))
    return {
        "provider": "Cloudflare Workers AI FLUX.2 Klein 4B",
        "configured": bool(configured),
        "generated_scenes": generated,
        "fallback_scenes": len(results) - generated,
        "unique_generated_plates": generated - reused,
        "reused_scenes": reused,
        "total_scenes": len(results),
        "scenes": results,
    }


def thumbnail_character_layout(width=1280,height=720):
    """Place a full-body recurring character safely inside the fixed 16:9 thumbnail."""
    sx=width/1280.0
    sy=height/720.0
    return int(round(300*sx)),int(round(420*sy)),1.5*min(sx,sy)


def render_project(project,outdir:Path,progress_callback=None):
    ffmpeg=shutil.which("ffmpeg")
    if not ffmpeg: raise RuntimeError("FFmpeg is not installed in the cloud worker")
    clips=[]; audios=[]; sd=outdir/"scenes"; sd.mkdir(exist_ok=True)
    voice_engine=None
    previous_scene_frame=None
    background_engine = "procedural illustrated backgrounds"
    background_cache = {}
    cache_granularity = choose_background_cache_granularity(project["scenes"])
    background_state = {
        "quota_exhausted": False,
        "unique_generated_plates": 0,
        "failed_keys": {},
        "cache_granularity": cache_granularity,
    }
    for i,scene in enumerate(project["scenes"]):
        scene["scene_index"]=i
        assign_scene_background(scene, project, sd, background_cache, background_state)
        if scene["background_generation"]["status"] == "generated":
            background_engine = "Cloudflare Workers AI FLUX.2 Klein 4B backgrounds with procedural stickman animation"
        wav=sd/f"voice_{i:03d}.wav"
        # Keep clip duration locked to the requested four-second beat (or final remainder).
        duration=float(scene["duration"])
        frames=max(1,int(round(duration*FPS)))
        clip_duration=frames/FPS
        wav,speech_seconds,engine=_prepare_scene_voice(
            scene["narration"],wav,sd,ffmpeg,clip_duration,i
        )
        voice_engine=engine
        frames_dir=sd/f"frames_{i:03d}"; frames_dir.mkdir(exist_ok=True)
        for f in range(frames):
            frame_path=frames_dir/f"frame_{f:05d}.png"
            draw_frame(scene,project,f,frames,frame_path)
            if i > 0 and f < 3 and previous_scene_frame is not None:
                with Image.open(frame_path) as current_image:
                    transitioned=blend_scene_transition(previous_scene_frame,current_image,f,3)
                    transitioned.save(frame_path,quality=94)
        # Retain only one decoded frame between scenes for a short visual dissolve.
        with Image.open(frames_dir/f"frame_{frames-1:05d}.png") as last_image:
            previous_scene_frame=last_image.convert("RGB").copy()
        clip=sd/f"clip_{i:03d}.mp4"
        width,height=dimensions(project.get("aspect_ratio","16:9"))
        camera=(scene.get("camera","") or "").lower()
        zoom_expr="min(zoom+0.0007,1.05)"
        x_expr="iw/2-(iw/zoom/2)"
        y_expr="ih/2-(ih/zoom/2)"
        if "pull-back" in camera:
            zoom_expr="max(1.05-on*0.0005,1.0)"
        elif "close-up" in camera:
            # The right-side story prop is the focal subject in close-up shots.
            # Keep both the focal prop and the recurring stickman in frame.
            # The former 1.35x crop centered on the prop pushed the character off-screen.
            zoom_expr="min(1.08+on*0.0003,1.12)"
            x_expr="iw/2-(iw/zoom/2)"
        if "lateral pan" in camera or "tracking" in camera:
            x_expr="min(iw-iw/zoom,max(0,iw/2-(iw/zoom/2)+on*0.22))"
        elif "gentle pan" in camera:
            x_expr="min(iw-iw/zoom,max(0,iw/2-(iw/zoom/2)-on*0.16))"
        if "tilt upward" in camera:
            y_expr="max(0,ih/2-(ih/zoom/2)-on*0.12)"
        camera_filter=f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':d=2:s={width}x{height}:fps=24,format=yuv420p"
        run([ffmpeg,"-y","-loglevel","error","-framerate",str(FPS),"-i",str(frames_dir/"frame_%05d.png"),
             "-vf",camera_filter,"-c:v","libx264","-preset","veryfast","-crf","19",str(clip)])
        shutil.rmtree(frames_dir,ignore_errors=True); gc.collect()
        # Pad each narration beat to its matching clip duration so the voice remains
        # distributed throughout the full episode instead of ending early and leaving silence.
        padded_wav=sd/f"voice_padded_{i:03d}.wav"
        pad_seconds=max(0.0,clip_duration-speech_seconds)
        run([ffmpeg,"-y","-loglevel","error","-i",str(wav),"-af",f"apad=pad_dur={pad_seconds:.3f}",
             "-t",f"{clip_duration:.3f}","-ar","24000","-ac","1",str(padded_wav)])
        ambience=sd/f"ambience_{i:03d}.wav"
        synthesize_ambience(scene,ambience,clip_duration)
        mixed=sd/f"mixed_audio_{i:03d}.wav"
        run([ffmpeg,"-y","-loglevel","error","-i",str(padded_wav),"-i",str(ambience),
             "-filter_complex","[0:a]volume=1.0[v];[1:a]volume=0.16[a];[v][a]amix=inputs=2:duration=first:dropout_transition=0[m]",
             "-map","[m]","-ar","24000","-ac","1",str(mixed)])
        clips.append(clip); audios.append(mixed)
        if progress_callback:
            progress_callback(i+1,len(project["scenes"]))
    concat=outdir/"clips.txt"; concat.write_text("".join(f"file '{x.resolve().as_posix()}'\n" for x in clips))
    audio_list=outdir/"audio.txt"; audio_list.write_text("".join(f"file '{x.resolve().as_posix()}'\n" for x in audios))
    silent=outdir/"silent.mp4"; voice=outdir/"voice.wav"; final=outdir/"final.mp4"
    run([ffmpeg,"-y","-loglevel","error","-f","concat","-safe","0","-i",str(concat),"-c","copy",str(silent)])
    run([ffmpeg,"-y","-loglevel","error","-f","concat","-safe","0","-i",str(audio_list),"-c:a","pcm_s16le",str(voice)])
    run([ffmpeg,"-y","-loglevel","error","-i",str(silent),"-i",str(voice),"-map","0:v","-map","1:a",
         "-c:v","copy","-af","apad","-c:a","aac","-b:a","192k","-shortest","-movflags","+faststart",str(final)])
    project["voice_engine"]=voice_engine
    project["background_engine"]=background_engine
    project["background_cache_granularity"] = cache_granularity
    project["background_generation"] = background_generation_summary(project["scenes"], cloudflare_ai_configured())
    # Matching illustrated 16:9 thumbnail with the recurring character and a <=4-word headline.
    thumb=outdir/"thumbnail.jpg"
    thumb_im=Image.new("RGB",(1280,720),PAPER); td=ImageDraw.Draw(thumb_im)
    first_scene=project.get("scenes",[{}])[0]
    ai_background=first_scene.get("ai_background_path")
    has_ai_plate=bool(ai_background and Path(ai_background).is_file())
    if has_ai_plate:
        # Match the thumbnail to the actual AI environment plate used by scene one.
        with Image.open(ai_background) as plate:
            plate=ImageOps.fit(plate.convert("RGB"),(1280,720),method=Image.Resampling.LANCZOS)
            thumb_im.paste(plate)
        td=ImageDraw.Draw(thumb_im)
    else:
        draw_background(thumb_im,td,0,0,first_scene)
        thumbnail_scene=dict(first_scene)
        thumbnail_scene["camera"]=""
        draw_story_details(thumb_im,td,0,0,thumbnail_scene)
        prop_prompt=scene_description(first_scene)
        draw_primary_story_prop(td,1280,720,story_prop_kind(prop_prompt),0.0,center_x=.56,center_y=.49,size_factor=.72)
        apply_house_texture(thumb_im,0)
    name=(first_scene.get("characters") or ["Narrator"])[0]
    color=project.get("characters",{}).get(name,{}).get("color","#34465a")
    rgb=tuple(int(color[k:k+2],16) for k in (1,3,5))
    # Keep the entire thumbnail hero visible with safe head and foot margins.
    thumb_x,thumb_y,thumb_scale=thumbnail_character_layout(1280,720)
    draw_person(td,thumb_x,thumb_y,thumb_scale,rgb,0,0,name,"observe")
    words=re.findall(r"[A-Za-z0-9']+",project.get("thumbnail_headline",project.get("title","STICKMAN STORY")).upper())[:4]
    headline=" ".join(words) or "STICKMAN STORY"
    # Slightly irregular parchment panel and serif lettering feel like part of the ink illustration.
    panel=[(852,206),(1218,198),(1227,548),(846,556)]
    td.polygon(panel,fill=(238,229,207))
    td.line(panel+[panel[0]],fill=INK,width=5,joint="curve")
    title_font_path="/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
    title_font=ImageFont.truetype(title_font_path,48) if Path(title_font_path).is_file() else font(48,True)
    lines=textwrap.wrap(headline,width=10)[:3]
    td.multiline_text((876,265),"\n".join(lines),font=title_font,fill=INK,spacing=10,stroke_width=0)
    apply_house_texture(thumb_im,0)
    thumb_vignette=Image.new("L",(1280,720),0); thumb_vd=ImageDraw.Draw(thumb_vignette)
    thumb_vd.ellipse((-154,-86,1434,806),fill=230)
    thumb_vignette=thumb_vignette.filter(ImageFilter.GaussianBlur(90))
    thumb_dark=Image.new("RGB",(1280,720),(15,16,15))
    thumb_im=Image.composite(thumb_im,thumb_dark,thumb_vignette)
    thumb_im.save(thumb,quality=92)
    project["thumbnail_path"]=str(thumb)
    # A completed project only needs its verified MP4, thumbnail and metadata.
    # Scene PNGs, per-scene WAV/MP3 files, intermediate clips and concat lists can
    # consume substantial disk space (especially for a 10-minute production).
    # Remove them only after both deliverables have been written successfully.
    shutil.rmtree(sd,ignore_errors=True)
    for temporary in (concat,audio_list,silent,voice):
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    return final
