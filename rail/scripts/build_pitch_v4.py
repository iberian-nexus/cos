# -*- coding: utf-8 -*-
import os, glob
BASE=next((c for c in glob.glob("/sessions/*/mnt/*BUSINESS UNITS/01.01_EPHEMERALL ENERGY") if os.path.isdir(c)),None); assert BASE
MK=os.path.join(BASE,"01.01.07_Marketing & Proof")
DECKS=os.path.join(MK,"Decks & One-Pagers")
WEB=os.path.join(MK,"Web"); WV=os.path.join(WEB,"Visuals Web"); RV=os.path.join(MK,"Renders & Visuals")
def IMG(*names):
    for n in names:
        for base in (WEB,WV,RV):
            p=os.path.join(base,n)
            if os.path.exists(p): return p
    print("MISSING IMG",names[0]); return os.path.join(WEB,names[0])
from pptx import Presentation
from pptx.util import Inches as I, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml.ns import qn
def C(h): return RGBColor(int(h[0:2],16),int(h[2:4],16),int(h[4:6],16))
DK="0B0B14"; DARK=C(DK); CARD=C("17172B"); ACC=C("5B7FFF"); ACCD=C("1242C8")
WHITE=C("FFFFFF"); LGRAY=C("D2D2DE"); GRAY=C("9A9AAD")
H="Space Grotesk"; B="Arial"
p=Presentation(); p.slide_width=I(13.333); p.slide_height=I(7.5)
def sl(bg=DARK):
    s=p.slides.add_slide(p.slide_layouts[6]); s.background.fill.solid(); s.background.fill.fore_color.rgb=bg; return s
def tx(s,x,y,w,h,runs,size=14,color=LGRAY,bold=False,italic=False,align=PP_ALIGN.LEFT,font=B,anchor=MSO_ANCHOR.TOP,sp=6,shadow=False):
    tb=s.shapes.add_textbox(I(x),I(y),I(w),I(h)); tf=tb.text_frame; tf.word_wrap=True; tf.vertical_anchor=anchor
    if isinstance(runs,str): runs=[runs]
    for i,ln in enumerate(runs):
        pa=tf.paragraphs[0] if i==0 else tf.add_paragraph(); pa.alignment=align; pa.space_after=Pt(sp); pa.space_before=Pt(0)
        r=pa.add_run(); r.text=ln; f=r.font; f.size=Pt(size); f.bold=bold; f.italic=italic; f.name=font; f.color.rgb=color
    return tb
def pic_cover(s,path,x,y,w,h):
    from PIL import Image as _Im
    try:
        iw,ih=_Im.open(path).size; ar_i=iw/ih; ar_b=w/h
        pc=s.shapes.add_picture(path,I(x),I(y),width=I(w),height=I(h))
        if ar_i>ar_b: cr=(1-ar_b/ar_i)/2; pc.crop_left=cr; pc.crop_right=cr
        else: cr=(1-ar_i/ar_b)/2; pc.crop_top=cr; pc.crop_bottom=cr
        return pc
    except Exception as e: print("img",os.path.basename(path),e)
def _sp(shape): return shape._element.spPr
def _clear(sp):
    for t in ('a:noFill','a:solidFill','a:gradFill','a:blipFill','a:pattFill','a:grpFill'):
        e=sp.find(qn(t));
        if e is not None: sp.remove(e)
def _put(sp,el):
    geom=sp.find(qn('a:prstGeom'))
    if geom is not None: geom.addnext(el)
    else: sp.insert(0,el)
def solid_a(shape,rgb,al):
    sp=_sp(shape); _clear(sp)
    sf=sp.makeelement(qn('a:solidFill'),{}); c=sp.makeelement(qn('a:srgbClr'),{'val':rgb})
    a=sp.makeelement(qn('a:alpha'),{'val':str(int(al*1000))}); c.append(a); sf.append(c); _put(sp,sf)
    shape.line.fill.background(); shape.shadow.inherit=False
def grad_a(shape,stops,ang=0):
    sp=_sp(shape); _clear(sp)
    gf=sp.makeelement(qn('a:gradFill'),{'rotWithShape':'1'}); lst=sp.makeelement(qn('a:gsLst'),{})
    for pos,rgb,al in stops:
        gs=sp.makeelement(qn('a:gs'),{'pos':str(int(pos*1000))}); c=sp.makeelement(qn('a:srgbClr'),{'val':rgb})
        a=sp.makeelement(qn('a:alpha'),{'val':str(int(al*1000))}); c.append(a); gs.append(c); lst.append(gs)
    gf.append(lst); gf.append(sp.makeelement(qn('a:lin'),{'ang':str(int(ang*60000)),'scaled':'1'})); _put(sp,gf)
    shape.line.fill.background(); shape.shadow.inherit=False
def rect(s,x,y,w,h): return s.shapes.add_shape(MSO_SHAPE.RECTANGLE,I(x),I(y),I(w),I(h))
def overlay(s,x,y,w,h,rgb,al): solid_a(rect(s,x,y,w,h),rgb,al)
def grad_left(s):  # dark left -> clear right, full slide
    grad_a(rect(s,0,0,13.333,7.5),[(0,DK,90),(55,DK,45),(100,DK,8)],ang=0)
def grad_full(s,al=58):  # even scrim
    overlay(s,0,0,13.333,7.5,DK,al)
def grad_bottom(s,x,y,w,h,top=0,bot=90):
    grad_a(rect(s,x,y,w,h),[(0,DK,top),(50,DK,int((top+bot)/2*0.6)),(100,DK,bot)],ang=5400000/60000 if False else 90)
def fullbg(s,img,mode="left"):
    pic_cover(s,img,0,0,13.333,7.5)
    if mode=="left": grad_full(s,40); grad_left(s)
    elif mode=="full": grad_full(s,60)
    elif mode=="heavy": grad_full(s,72)
def glass(s,x,y,w,h,al=78,line=True):
    sh=s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,I(x),I(y),I(w),I(h))
    try: sh.adjustments[0]=0.05
    except Exception: pass
    solid_a(sh,"12122A",al)
    if line:
        sh.line.color.rgb=ACC; sh.line.width=Pt(0.75)
        # soften line alpha
        lnEl=sh.line._get_or_add_ln(); s2=lnEl.find(qn('a:solidFill'))
        if s2 is not None:
            cc=s2.find(qn('a:srgbClr'));
            if cc is not None: cc.append(sh._element.makeelement(qn('a:alpha'),{'val':'38000'}))
    return sh
def kick(s,t,x=0.7,y=0.55,color=ACC): tx(s,x,y,11.8,0.35,t.upper(),size=11.5,color=color,bold=True,font=H)
def rule(s,x,y,w,color=ACC):
    ln=rect(s,x,y,w,0.028); ln.fill.solid(); ln.fill.fore_color.rgb=color; ln.line.fill.background(); ln.shadow.inherit=False
def photo_tile(s,x,y,w,h,img,label,desc=None,lsize=15,dsize=10.5):
    pic_cover(s,img,x,y,w,h)
    grad_a(rect(s,x,y,w,h),[(0,DK,6),(45,DK,22),(100,DK,90)],ang=90)
    yy=y+h-(1.05 if desc else 0.55)
    tx(s,x+0.25,yy,w-0.4,0.35,label,size=lsize,bold=True,color=WHITE,font=H,shadow=True)
    if desc: tx(s,x+0.25,yy+0.36,w-0.45,0.65,desc,size=dsize,color=LGRAY)

# ===== S1 HERO =====
s=sl(); fullbg(s,IMG("WAYPOINT_SMART_STOP_al_atardecer.png"),"left")
tx(s,0.75,0.6,7,0.3,"EPHEMERALL ENERGY",size=13,bold=True,color=WHITE,font=H)
tx(s,0.75,0.95,7,0.3,"MODULAR EV CHARGING INFRASTRUCTURE & SERVICES",size=9.5,bold=True,color=ACC,font=H)
tx(s,0.75,2.35,7.4,2.2,["The next round of EV charging","won't be won on kilowatts alone.","It will be won on the quality","of the stop."],size=25,bold=True,color=WHITE,font=H,sp=3)
tx(s,0.75,4.7,6.2,1.1,"The service layer that turns your charging station into the stop drivers choose. You manage the charging. WAYPOINT handles the rest.",size=13.5,color=LGRAY)
tx(s,0.75,6.2,8,0.4,"For CPOs · investors · landowners   ·   Europe · US · LATAM",size=11,color=LGRAY)

# ===== S2 THE SHIFT (POV bg) =====
s=sl(); fullbg(s,IMG("POV_interior_coche_aviso_Take_a_break_y_ruta_al_rest_stop.png","WAYPOINT_SMART_STOP_al_atardecer.png"),"left")
kick(s,"The shift · where value moves")
tx(s,0.7,1.0,7.8,1.15,"When charging drops to minutes, differentiation moves to the stop.",size=26,bold=True,color=WHITE,font=H)
tx(s,0.7,2.35,7.1,0.6,"Fast charging commoditizes the electron. What sets a network apart is no longer the charger — it's the stop the driver chooses.",size=12.5,color=LGRAY)
g=glass(s,0.7,3.15,5.6,2.35); tx(s,1.0,3.4,5,0.35,"TODAY",size=12,bold=True,color=GRAY,font=H)
tx(s,1.0,3.72,5,0.7,"20–45 min",size=28,bold=True,color=WHITE,font=H)
tx(s,1.0,4.55,5.1,0.9,"The driver stops because the battery demands it. Services live off that captive wait.",size=11.5,color=LGRAY)
g=glass(s,6.5,3.15,5.6,2.35,al=82); 
gg=g  # accent border already
tx(s,6.8,3.4,5,0.35,"TOMORROW",size=12,bold=True,color=ACC,font=H)
tx(s,6.8,3.72,5,0.7,"8–12 min",size=28,bold=True,color=WHITE,font=H)
tx(s,6.8,4.55,5.1,0.9,"The wait disappears. The stop must be chosen — and the service model changes with it.",size=11.5,color=LGRAY)
tx(s,0.7,5.95,12,0.6,"The stop is no longer justified by the charger. It's justified by the driver.",size=16,bold=True,color=WHITE,align=PP_ALIGN.CENTER,font=H)

# ===== S3 CPO BENEFITS (lounge bg) =====
s=sl(); fullbg(s,IMG("WAYPOINT_SMART_STOP_al_atardecer.png"),"heavy")
kick(s,"What the CPO gets")
tx(s,0.7,1.0,12,0.8,"You deliver the kilowatts. WAYPOINT delivers the place.",size=29,bold=True,color=WHITE,font=H)
ben=[("TURNKEY SPACE LAYER","The amenity space around your chargers — designed, built and operated by us."),
     ("ZERO OPERATIONS BURDEN","You run the charging. We handle service, retail, rest and the full experience, every day."),
     ("A NETWORK THAT STANDS OUT","The stop drivers choose, not the one they settle for. Quality that differentiates your network."),
     ("DRIVER LOYALTY","Better service and accumulated benefits bring drivers back. The next stop already has a name."),
     ("ON-SITE SERVICES","F&B, retail, rest and specialized services — configurable by format and business model."),
     ("FAST, LOW-RISK ROLLOUT","Factory-built, installed in weeks, relocatable. Scale without two-year builds.")]
for i,(t,b) in enumerate(ben):
    x=0.7+(i%3)*4.06; y=2.15+(i//3)*1.95; glass(s,x,y,3.8,1.75,al=72)
    tx(s,x+0.28,y+0.2,3.3,0.55,t,size=12.5,bold=True,color=ACC,font=H)
    tx(s,x+0.28,y+0.78,3.35,0.9,b,size=10.5,color=LGRAY)
tx(s,0.7,6.25,12,0.4,"You manage the charging. WAYPOINT handles the rest.",size=13,italic=True,color=LGRAY,align=PP_ALIGN.CENTER)

# ===== S4 PRODUCT — format photo tiles =====
s=sl(); kick(s,"The product")
tx(s,0.7,1.0,12,0.5,"WAYPOINT is the network. SMART STOP is the unit.",size=15,color=GRAY,font=H)
tx(s,0.7,1.5,12,0.9,"WAYPOINT SMART STOP. Three formats. One network.",size=30,bold=True,color=WHITE,font=H)
fmts=[("URBAN","In the city or its outskirts. Single, complete building. Flexible footprint.","WAYPOINT_URBAN.png"),
      ("INTERURBAN","On the route between cities. Modular clustering. 24/7 operation.","WAYPOINT_INTERURBAN.png"),
      ("CITY","In the urban core, over an existing point. Compact module. High footfall.","WAYPOINT_CITY.png")]
for i,(t,b,img) in enumerate(fmts):
    x=0.7+i*4.06; photo_tile(s,x,2.75,3.8,3.15,IMG(img),t,b,lsize=17,dsize=11)
tx(s,0.7,6.15,12,0.4,"Three units. One network. Any moment of the journey.",size=13,italic=True,color=GRAY,align=PP_ALIGN.CENTER)

# ===== S5 SECTORS — photo tiles =====
s=sl(); kick(s,"Application sectors")
tx(s,0.7,1.0,12,0.7,"One platform for every sector.",size=30,bold=True,color=WHITE,font=H)
secs=[("LIGHT VEHICLES","Cars on corridors, urban hubs and ultra-fast stations.","LIGHT_VEHICLES.jpg"),
      ("TRUCK & FLEET","Trucks and professional fleets on logistics corridors.","TRUCK_&_FLEET.jpg"),
      ("DESTINATION","Stadiums, airports, malls and high-traffic events.","DESTINATION.jpg"),
      ("REMOTE & OFF-GRID","No grid access. Autonomous deployment with storage.","REMOTE_&_OFF-GRID.jpg")]
for i,(t,b,img) in enumerate(secs):
    x=0.7+i*3.04; photo_tile(s,x,1.95,2.85,4.1,IMG(img),t,b,lsize=13.5,dsize=10)
tx(s,0.7,6.25,12,0.4,"Same platform. Same standard. Any sector.",size=13,italic=True,color=GRAY,align=PP_ALIGN.CENTER)

# ===== S6 BUSINESS MODEL (lounge bg) =====
s=sl(); fullbg(s,IMG("Interior_WAYPOINT_lounge_al_atardecer.png"),"heavy")
kick(s,"The business model")
tx(s,0.7,1.0,12,0.7,"Three ways to engage. One platform.",size=30,bold=True,color=WHITE,font=H)
tx(s,0.7,1.8,11.9,0.5,"Three configurations to fit any CPO business model — from fast market entry to fully bespoke.",size=13,color=LGRAY)
ser=[("E-CORE","The network's standard finish. Fast, recognizable deployment. Built to enter new markets with a clear identity."),
     ("BRANDED","Strategic combination of identities. EPHEMERALL's architectural quality with the client's brand at the front."),
     ("SIGNATURE","Client-specific development. Full customization of design, materials and experience for projects with their own identity.")]
for i,(t,b) in enumerate(ser):
    x=0.7+i*4.06; glass(s,x,2.65,3.8,2.95,al=76)
    tx(s,x+0.3,2.9,3.2,0.3,"SERIES",size=10,bold=True,color=GRAY,font=H)
    tx(s,x+0.3,3.2,3.2,0.4,t,size=18,bold=True,color=ACC,font=H); rule(s,x+0.32,3.78,0.55)
    tx(s,x+0.3,3.98,3.25,1.5,b,size=11,color=LGRAY)
tx(s,0.7,5.9,12,0.4,"One platform. Three configurations. Any business model.",size=13,italic=True,color=LGRAY,align=PP_ALIGN.CENTER)

# ===== S7 SERVICES (services lounge bg) =====
s=sl(); fullbg(s,IMG("Interior_WAYPOINT_SMART_STOP_lounge_servicios_y_zona_de_trabajo.png"),"left")
kick(s,"On-site value")
tx(s,0.7,1.0,7.2,0.8,"Services worth stopping for.",size=29,bold=True,color=WHITE,font=H)
tx(s,0.7,1.9,6.4,0.8,"An integrated offering that drives utilization and loyalty. Configurable by format and business model.",size=12.5,color=LGRAY)
svc=[("FOOD & BEVERAGE","Coffee, dining, healthy fast food. 24/7 in Truck & Fleet."),
     ("CONVENIENCE","Travel store, essential products, curated retail."),
     ("REST","Lounge, rest cabins, relaxation areas."),
     ("CONNECTIVITY","High-speed WiFi, workspaces, quiet zones."),
     ("HYGIENE","Private showers, restrooms, changing rooms."),
     ("SPECIALIZED","Laundry, lockers, pet-friendly, family zone.")]
for i,(t,b) in enumerate(svc):
    x=0.7+(i%2)*3.55; y=3.0+(i//2)*1.12
    tx(s,x,y,3.4,0.3,t,size=12,bold=True,color=ACC,font=H)
    tx(s,x,y+0.32,3.45,0.7,b,size=10.5,color=LGRAY)
tx(s,0.7,6.5,7,0.4,"The offering adjusts to the driver. The operational quality does not.",size=11,italic=True,color=LGRAY)

# ===== S8 OPERATING PARTNER (exterior bg) =====
s=sl(); fullbg(s,IMG("Interior_WAYPOINT_lounge_operativo_con_personal_y_conductores.png"),"left")
kick(s,"Your operating partner")
tx(s,0.7,1.0,8,0.8,"WAYPOINT handles it.",size=31,bold=True,color=WHITE,font=H)
tx(s,0.7,1.95,6.4,1.4,"Everything inside the WAYPOINT SMART STOP is EPHEMERALL ENERGY's responsibility — from day one and throughout the asset's life.",size=13,color=LGRAY)
op=[("EXPERIENTIAL","We design the experience","Every detail built so the driver wants to return."),
    ("OPERATED","We run it day by day","Our team keeps the standard, services and experience, every day."),
    ("GLOBAL","We sustain it in any country","The same operation wherever WAYPOINT is installed.")]
for i,(t,h,b) in enumerate(op):
    y=3.5+i*1.0
    tx(s,0.7,y,3.0,0.3,t,size=12,bold=True,color=ACC,font=H)
    tx(s,3.05,y,4.0,0.3,h,size=12,bold=True,color=WHITE,font=H)
    tx(s,3.05,y+0.32,4.3,0.6,b,size=10.5,color=LGRAY)
tx(s,0.7,6.6,7,0.4,"You manage the charging. WAYPOINT handles the rest.",size=13,bold=True,color=WHITE,font=H)

# ===== S9 BUILT TO SCALE (world map bg) =====
s=sl(); fullbg(s,IMG("Red_global_WAYPOINT_mapa_de_presencia_activa.png"),"full")
kick(s,"A system designed to scale")
tx(s,0.7,1.0,12,0.7,"Built to scale.",size=31,bold=True,color=WHITE,font=H)
tx(s,0.7,1.8,11.9,0.5,"Four characteristics that make WAYPOINT a network, not a standalone product.",size=13,color=LGRAY)
sc=[("01","MODULAR","Factory-built. Installed in weeks. Scalable to the site."),
    ("02","OPERABLE","Operated end-to-end by EPHEMERALL ENERGY."),
    ("03","SMART","Bookings, pre-orders and contextual services from the app."),
    ("04","REPLICABLE","Same platform. Adaptable to any location or format.")]
for i,(n,t,b) in enumerate(sc):
    x=0.7+(i%2)*6.06; y=2.7+(i//2)*1.75; glass(s,x,y,5.8,1.55,al=74)
    tx(s,x+0.3,y+0.22,1.2,0.6,n,size=22,bold=True,color=ACC,font=H)
    tx(s,x+1.5,y+0.24,4.0,0.35,t,size=14,bold=True,color=WHITE,font=H)
    tx(s,x+1.5,y+0.66,4.1,0.8,b,size=11.5,color=LGRAY)

# ===== S10 WHY THE STOP ENDURES (dark, typographic) =====
s=sl()
kick(s,"Why the stop endures")
tx(s,0.7,1.25,12,0.8,"Technology evolves. Biology doesn't.",size=34,bold=True,color=WHITE,font=H)
tx(s,0.7,2.5,3.4,1.2,"2–3 h",size=46,bold=True,color=ACC,font=H)
tx(s,4.3,2.55,8.2,1.5,"Every 2 to 3 hours at the wheel, the driver needs to stop. The maximum recommended continuous driving time — a human constant, not a technological one. Durable demand for the stop.",size=14,color=LGRAY)
glass(s,0.7,4.5,5.6,1.55,al=70,line=False)
tx(s,1.0,4.72,5,0.35,"TECHNOLOGY EVOLVES",size=12,bold=True,color=GRAY,font=H)
tx(s,1.0,5.12,5.1,0.9,"Batteries improve. Charging is faster. Autonomous driving is getting closer.",size=12,color=LGRAY)
glass(s,6.5,4.5,5.6,1.55,al=82)
tx(s,6.8,4.72,5,0.35,"BIOLOGY DOESN'T",size=12,bold=True,color=ACC,font=H)
tx(s,6.8,5.12,5.1,0.9,"The driver still needs to rest. Eat. Stretch. Recharge themselves.",size=12,color=LGRAY)
tx(s,0.7,6.35,12,0.5,"And that's where WAYPOINT begins.",size=16,bold=True,color=WHITE,align=PP_ALIGN.CENTER,font=H)

# ===== S11 GROUP + TRACTION (dark) =====
s=sl()
kick(s,"The group behind the network")
tx(s,0.7,1.0,12,1.2,"We've spent years designing and operating spaces. Now also in electric mobility.",size=25,bold=True,color=WHITE,font=H)
tx(s,0.7,2.35,11.9,1.0,"The group operates high-demand spaces internationally. Three business units — energy, padel and fan zones — plus Sagan, the cross-cutting real-estate vertical, share one industrialized modular system and one daily service standard. WAYPOINT takes that system to electric mobility.",size=13,color=LGRAY)
stats=[("15+","years of experience"),("300+","projects delivered"),("20.000+","sqm installed"),("7","active countries")]
for i,(n,t) in enumerate(stats):
    x=0.7+i*3.04; glass(s,x,3.85,2.8,1.55,al=70,line=False)
    tx(s,x,4.05,2.8,0.7,n,size=30,bold=True,color=ACC,align=PP_ALIGN.CENTER,font=H)
    tx(s,x,4.92,2.8,0.4,t,size=11.5,color=LGRAY,align=PP_ALIGN.CENTER)
tx(s,0.7,5.8,12,0.5,"The experience of operating isn't improvised. It's inherited.",size=15,italic=True,color=GRAY,align=PP_ALIGN.CENTER,font=H)
tx(s,0.7,6.5,12,0.4,"EPHEMERALL GROUP · Energy · Padel · Fan Zone  —  Sagan: cross-cutting real-estate vertical",size=12,bold=True,color=ACC,align=PP_ALIGN.CENTER,font=H)

# ===== S12 TEAM (photos) =====
s=sl()
kick(s,"Who leads it")
tx(s,0.7,1.0,12,0.7,"The team that stands behind the network.",size=29,bold=True,color=WHITE,font=H)
team=[("Xavier Gil","CEO, EPHEMERALL GROUP","Xavier_Gil.png"),
      ("Benjamin Bartsch","MD, EPHEMERALL ENERGY","Benjamin_Bartsch.jpg"),
      ("Iván Moreno","COO, EPHEMERALL ENERGY","Ivan_Moreno.png"),
      ("Pierre Zamorano","CFO, EPHEMERALL GROUP","Pierre_Zamorano.png"),
      ("Beatriz Furtado","Dir. Marketing & Comms","Beatriz_Furtado.png"),
      ("Joan Busquets","Legal Counsel, EE","Joan_Busquets.png")]
for i,(n,role,img) in enumerate(team):
    x=0.7+(i%3)*4.06; y=2.1+(i//3)*2.15; glass(s,x,y,3.8,1.9,al=60,line=False)
    photo_tile_ok=True
    pic_cover(s,IMG(img),x+0.2,y+0.2,1.15,1.5)
    tx(s,x+1.55,y+0.35,2.15,0.35,n,size=13.5,bold=True,color=WHITE,font=H)
    tx(s,x+1.55,y+0.78,2.15,0.5,role,size=9.5,bold=True,color=ACC,font=H)
    tx(s,x+1.55,y+1.18,2.15,0.5,"·",size=9,color=GRAY)
tx(s,0.7,6.5,12,0.4,"One point of contact. A full structure behind it.",size=12,italic=True,color=GRAY,align=PP_ALIGN.CENTER)

# ===== S13 CTA (atardecer bg) =====
s=sl(); fullbg(s,IMG("WAYPOINT_SMART_STOP_al_atardecer.png"),"left")
tx(s,0.9,0.9,11.5,0.4,"LET'S BUILD THE NETWORK",size=13,bold=True,color=ACC,font=H)
tx(s,0.9,1.75,11.5,1.8,["The partner that designs,","operates, and grows with you","in every market."],size=37,bold=True,color=WHITE,font=H,sp=2)
tx(s,0.9,4.4,10.5,0.5,"Tell us about your charging network, your site, or your capital. We come back with a first feasibility view.",size=14,color=LGRAY)
tx(s,0.9,6.4,12,0.35,"Benjamin Bartsch · Managing Director, Ephemerall Energy",size=13,bold=True,color=WHITE,font=H)
tx(s,0.9,6.82,12,0.35,"b.bartsch@ephemerallgroup.com · www.ephemerallenergy.com",size=11,color=LGRAY)

out=os.path.join(DECKS,"20260724_Ephemerall_Energy_Pitch_CPO_EN_v4.pptx")
p.save(out)
print("GUARDADO:",os.path.basename(out),"| slides:",len(p.slides._sldIdLst),"| MB:",round(os.path.getsize(out)/1e6,2))
