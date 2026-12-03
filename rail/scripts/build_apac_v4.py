import os, glob
BASE=next((c for c in glob.glob("/sessions/*/mnt/*BUSINESS UNITS/01.01_EPHEMERALL ENERGY") if os.path.isdir(c)),None); assert BASE
MK=os.path.join(BASE,"01.01.07_Marketing & Proof"); DECKS=os.path.join(MK,"Decks & One-Pagers")
IMG_CITY=os.path.join(MK,"Web","Visuals Web","City Solution.jpeg")
IMG_INTER=os.path.join(MK,"Web","Visuals Web","Interurban_Small_Lounge.jpg")
print("city",os.path.exists(IMG_CITY),"inter",os.path.exists(IMG_INTER))
from pptx import Presentation
from pptx.util import Inches as I, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
DARK=RGBColor(0x1A,0x1A,0x2E); BLUE=RGBColor(0x4E,0xAD,0xEA); WHITE=RGBColor(0xFF,0xFF,0xFF)
GRAY=RGBColor(0x8A,0x87,0xA0); LGRAY=RGBColor(0xC7,0xC5,0xD0); CARD=RGBColor(0x24,0x24,0x3C); CARD2=RGBColor(0x14,0x2A,0x40)
H="Georgia"; B="Calibri"
def newp():
    p=Presentation(); p.slide_width=I(13.333); p.slide_height=I(7.5); return p
def sl(p):
    s=p.slides.add_slide(p.slide_layouts[6]); s.background.fill.solid(); s.background.fill.fore_color.rgb=DARK; return s  # SIEMPRE mismo fondo
def tx(s,x,y,w,h,runs,size=14,color=LGRAY,bold=False,italic=False,align=PP_ALIGN.LEFT,font=B,anchor=MSO_ANCHOR.TOP,sp=5):
    tb=s.shapes.add_textbox(I(x),I(y),I(w),I(h)); tf=tb.text_frame; tf.word_wrap=True; tf.vertical_anchor=anchor
    if isinstance(runs,str): runs=[runs]
    for i,ln in enumerate(runs):
        pa=tf.paragraphs[0] if i==0 else tf.add_paragraph(); pa.alignment=align; pa.space_after=Pt(sp)
        r=pa.add_run(); r.text=ln; f=r.font; f.size=Pt(size); f.bold=bold; f.italic=italic; f.name=font; f.color.rgb=color
def card(s,x,y,w,h,fill=CARD):
    sh=s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,I(x),I(y),I(w),I(h)); sh.fill.solid(); sh.fill.fore_color.rgb=fill; sh.line.fill.background(); sh.shadow.inherit=False
def hdr(s,sec):
    tx(s,0.6,0.3,8,0.35,"EPHEMERALL ENERGY  ·  WAYPOINT SMART STOP",size=12,color=BLUE,bold=True,font=H)
    tx(s,8.3,0.32,4.4,0.35,sec,size=11,color=GRAY,align=PP_ALIGN.RIGHT)
def pic(s,path,x,y,w):
    try: s.shapes.add_picture(path,I(x),I(y),width=I(w))
    except Exception as e: print("img err",e)
def solutions_slide(p):
    s=sl(p); hdr(s,"Our Solutions")
    tx(s,0.6,0.95,12,0.55,"Our Solutions: City & Interurban",size=27,bold=True,color=WHITE,font=H)
    tx(s,0.6,1.6,12.1,0.4,"One modular platform, configured by location — automated retail, F&B and services around the charge.",size=13,color=LGRAY)
    pic(s,IMG_CITY,0.6,2.15,5.9); pic(s,IMG_INTER,6.85,2.15,5.9)
    tx(s,0.6,5.55,5.9,0.4,"CITY — urban charging hubs",size=15,bold=True,color=BLUE,font=H)
    tx(s,0.6,5.95,5.9,0.9,"Compact service module · short dwell, grab-and-go · unattended 24/7.",size=12.5,color=LGRAY)
    tx(s,6.85,5.55,5.9,0.4,"INTERURBAN — highway corridors",size=15,bold=True,color=BLUE,font=H)
    tx(s,6.85,5.95,5.9,0.9,"Modular 6×3 m units · longer dwell (20–45 min) · full food, rest & retail.",size=12.5,color=LGRAY)

# ================= AMAZON =================
p=newp()
s=sl(p)
tx(s,0.9,1.35,11.6,1.2,"EPHEMERALL ENERGY  ×  AMAZON JUST WALK OUT",size=30,bold=True,color=WHITE,font=H)
tx(s,0.9,2.65,11,0.6,"Frictionless retail for the Waypoint Smart Stop",size=23,color=BLUE,font=H)
tx(s,0.9,3.45,11,0.4,"Videocall · 5 August 2026 · Xavier Gil & Benjamin Bartsch — João Pedro Santos",size=14,italic=True,color=LGRAY)
tx(s,0.9,6.65,11,0.4,"Ephemerall Group, S.L. · Confidential — for discussion purposes only",size=11,color=GRAY)
s=sl(p); hdr(s,"Who We Are")
tx(s,0.6,1.0,12,0.6,"The Electric-Mobility Services Business Unit",size=30,bold=True,color=WHITE,font=H)
tx(s,0.6,1.75,12,0.9,"We design, build and operate modular service infrastructure for the new electric charging hubs — an international network in expansion. Fast charging removes the wait and opens a new space: the stop the driver chooses to make.",size=15,color=LGRAY)
for i,(t,b) in enumerate([("Design & build","Modular, off-site, ~14 weeks."),("Operate","One standard across the network."),("Scale","5 countries · 80+ pipeline.")]):
    x=0.6+i*4.12; card(s,x,3.1,3.85,2.2); tx(s,x+0.3,3.35,3.3,0.5,t,size=16,bold=True,color=BLUE,font=H); tx(s,x+0.3,3.95,3.3,1.2,b,size=13,color=LGRAY)
tx(s,0.6,5.7,12,0.5,"Waypoint Smart Stop — a new category of intelligent stop, designed around the reason to stop.",size=13,italic=True,color=GRAY)
solutions_slide(p)
s=sl(p); hdr(s,"The Fit")
tx(s,0.6,1.0,12,0.6,"Just Walk Out Is the Retail Core",size=28,bold=True,color=WHITE,font=H)
card(s,0.6,1.9,5.85,3.7); tx(s,0.95,2.15,5.2,0.4,"What the Smart Stop needs",size=15,bold=True,color=WHITE)
tx(s,0.95,2.65,5.2,2.8,["· 24/7 retail without permanent staff","· Fast, frictionless purchases for a short stop","· Proven tech drivers already trust","· A partner able to scale internationally"],size=13,color=LGRAY,sp=9)
card(s,6.85,1.9,5.85,3.7,fill=CARD2); tx(s,7.2,2.15,5.2,0.4,"What JWO gains",size=15,bold=True,color=BLUE)
tx(s,7.2,2.65,5.2,2.8,["· A new deployment format beyond stadiums & airports","· Predictable, recurring traffic at charging hubs","· A partner handling infra, permits & operations","· Entry into markets where JWO is not present"],size=13,color=LGRAY,sp=9)
s=sl(p)
tx(s,0.9,1.3,11.5,0.5,"THE KEY QUESTION FOR TODAY",size=14,bold=True,color=BLUE)
tx(s,0.9,2.0,11.5,2.0,"Where do you see Just Walk Out — as the technology provider for the store, or as a partner in the full operation too?",size=26,bold=True,color=WHITE,font=H)
tx(s,0.9,4.4,11.5,1.8,["Option A — Technology layer: JWO powers the automated store; Ephemerall runs infrastructure, retail operation, logistics and replenishment.","Option B — Extended role: JWO also contributes to store operation, supply and logistics, deepening the joint offer.","Understanding this shapes the commercial model and the pilot scope."],size=15,color=LGRAY,sp=10)
s=sl(p); hdr(s,"Market Overlap")
tx(s,0.6,1.0,12,0.6,"Two Plays, One Partnership",size=28,bold=True,color=WHITE,font=H)
card(s,0.6,1.9,5.85,3.5,fill=CARD2); tx(s,0.95,2.15,5.3,0.5,"PLAY 1 · Deploy where we overlap",size=14,bold=True,color=BLUE)
tx(s,0.95,2.85,5.2,2.4,"JWO is live in UK · US · Australia (+ CA, FR, UAE). Ephemerall has an active pipeline in UK · US · Australia — joint pilots in shared markets are the fastest route.",size=13,color=LGRAY)
card(s,6.85,1.9,5.85,3.5); tx(s,7.2,2.15,5.3,0.5,"PLAY 2 · Enter new markets via Ephemerall",size=14,bold=True,color=BLUE)
tx(s,7.2,2.85,5.2,2.4,"JWO does not operate in Germany · Spain · Brazil — core Ephemerall pipeline markets. Smart Stop deployments can carry JWO into them with a local partner handling everything around the store.",size=13,color=LGRAY)
tx(s,0.6,5.6,12,0.4,"Pipeline references on request across DE, ES, UK, AU, BR and US.",size=12,italic=True,color=GRAY)
s=sl(p)
tx(s,0.9,0.95,11,0.7,"Discussion for Today",size=32,bold=True,color=WHITE,font=H)
for i,t in enumerate(["Which format fits first — City (urban) or Interurban (corridor)?","JWO's role: technology layer, or extended operation? (the key question)","Technical needs: store formats, minimum footprint, connectivity","Shared markets vs new-market entry — pick a pilot and a timeline"]):
    yy=2.0+i*0.95; c=s.shapes.add_shape(MSO_SHAPE.OVAL,I(1.0),I(yy),I(0.45),I(0.45)); c.fill.solid(); c.fill.fore_color.rgb=BLUE; c.line.fill.background(); c.shadow.inherit=False
    tx(s,1.0,yy-0.03,0.45,0.5,str(i+1),size=14,bold=True,color=WHITE,align=PP_ALIGN.CENTER,anchor=MSO_ANCHOR.MIDDLE,font=H)
    tx(s,1.7,yy-0.05,10.6,0.55,t,size=16,color=LGRAY,anchor=MSO_ANCHOR.MIDDLE)
tx(s,0.9,6.2,12,0.4,"Xavier Gil · CEO  |  Benjamin Bartsch · Managing Director, Ephemerall Energy",size=13,bold=True,color=WHITE)
tx(s,0.9,6.6,11,0.4,"xgil@ephemerallgroup.com · b.bartsch@ephemerallgroup.com",size=12,color=GRAY)
pass  # Amazon deck not rebuilt in APAC v4

# ================= APAC =================
p=newp()
s=sl(p)
tx(s,0.9,1.5,11.6,0.8,"EPHEMERALL ENERGY",size=40,bold=True,color=WHITE,font=H)
tx(s,0.9,2.55,11.5,0.7,"Asia-Pacific Partner Briefing",size=28,color=BLUE,font=H)
tx(s,0.9,3.5,10.5,0.5,"Modular service infrastructure for the electric-mobility era — a partnership introduction.",size=16,italic=True,color=LGRAY)
tx(s,0.9,6.6,11,0.4,"Ephemerall Group, S.L. · 2026 · Confidential — for discussion purposes only",size=11,color=GRAY)
s=sl(p); hdr(s,"The Business Unit")
tx(s,0.6,1.0,12,0.6,"The Electric-Mobility Services Business Unit",size=30,bold=True,color=WHITE,font=H)
tx(s,0.6,1.75,12,0.9,"Ephemerall Energy is the Group's dedicated business unit for electric-mobility infrastructure services — an international network in expansion. We design, build and operate modular service infrastructure for the new electric charging hubs.",size=15,color=LGRAY)
for i,(t,b) in enumerate([("15+ yrs","International track record"),("300+","Projects completed"),("20K+ m²","Industrial capacity"),("7","Countries active")]):
    x=0.6+i*3.08; card(s,x,3.15,2.85,2.15); tx(s,x,3.4,2.85,0.7,t,size=22,bold=True,color=BLUE,font=H,align=PP_ALIGN.CENTER); tx(s,x+0.15,4.25,2.55,0.9,b,size=12,color=LGRAY,align=PP_ALIGN.CENTER)
tx(s,0.6,5.7,12,0.5,"Part of Ephemerall Group — three business units: Energy · Padel · Fan Zone — with Sagan as the cross-cutting real-estate vertical.",size=13,italic=True,color=GRAY)
s=sl(p); hdr(s,"The Opportunity")
tx(s,0.6,1.0,12,0.55,"What If Stopping Were the Best Part of the Journey?",size=27,bold=True,color=WHITE,font=H)
tx(s,0.6,1.8,12,0.7,"Fast charging removes the wait and opens a new space: the driver chooses where to stop. Every 2–3 hours behind the wheel, a human still needs to stop — technology evolves, biology doesn't.",size=15,color=LGRAY)
for i,(t,b) in enumerate([("$240B+","EV charging market by 2033"),("25% CAGR","2025–2033"),("20–45 min","Dwell time per charge"),("1 in 5","Public charge attempts fail")]):
    x=0.6+i*3.08; tx(s,x,3.0,2.85,0.7,t,size=24,bold=True,color=BLUE,font=H,align=PP_ALIGN.CENTER); tx(s,x+0.1,3.75,2.65,0.9,b,size=12,color=LGRAY,align=PP_ALIGN.CENTER)
card(s,0.6,4.6,12.13,1.7); tx(s,1.0,4.85,11.3,1.3,"Most charging stations today are bare parking lots — no reason to stay. Stations without services will lose traffic to those that give drivers a reason to choose them.",size=15,color=LGRAY)
s=sl(p); hdr(s,"The Product")
tx(s,0.6,1.0,12,0.55,"Waypoint Smart Stop — One Platform, Four Environments",size=26,bold=True,color=WHITE,font=H)
tx(s,0.6,1.7,12,0.5,"A new category of intelligent stop. Same platform, same operational standard, configured by location:",size=14,color=LGRAY)
for i,(t,b) in enumerate([("CITY","Compact service module for urban charging hubs."),("INTERURBAN","Modular 6×3 m units along highway corridors."),("URBAN","Complete service building for high-traffic sites."),("OFF-GRID","Autonomous units where the grid doesn't reach.")]):
    x=0.6+(i%2)*6.15; y=2.4+(i//2)*1.9; card(s,x,y,5.85,1.65); tx(s,x+0.3,y+0.2,5.3,0.4,t,size=16,bold=True,color=BLUE,font=H); tx(s,x+0.3,y+0.7,5.3,0.8,b,size=13,color=LGRAY)
solutions_slide(p)
s=sl(p); hdr(s,"Business Model")
tx(s,0.6,1.0,12,0.6,"One-Time + Recurring: Two Complementary Layers",size=26,bold=True,color=WHITE,font=H)
card(s,0.6,1.9,5.85,3.5); tx(s,0.95,2.15,5.2,0.4,"ONE-TIME · Infrastructure",size=15,bold=True,color=BLUE)
tx(s,0.95,2.65,5.2,2.6,["· Design & engineering per site","· Licensing & permits, fully managed","· Modular fabrication & install (~14 weeks)","· Relocatable by design"],size=13,color=LGRAY,sp=9)
card(s,6.85,1.9,5.85,3.5,fill=CARD2); tx(s,7.2,2.15,5.2,0.4,"RECURRING · Operation",size=15,bold=True,color=BLUE)
tx(s,7.2,2.65,5.2,2.6,["· Retail, F&B & convenience services","· Digital services, advertising & partnerships","· Maintenance & operations support","· Flexible operator / ownership models"],size=13,color=LGRAY,sp=9)
tx(s,0.6,5.6,12.1,0.8,"Two moments of value: we monetize the build once, then the operation continuously — the recurring layer is the compounding asset.",size=13,italic=True,color=LGRAY)
s=sl(p); hdr(s,"Value Capture & Scale")
tx(s,0.6,0.95,12.2,0.55,"How We Capture Value \u2014 From the Module to the Service Layer",size=24,bold=True,color=WHITE,font=H)
tx(s,0.6,1.62,12.1,0.5,"Vertically integrated \u2014 we capture value at every layer of the chain, and the recurring service layer is the revenue beyond energy.",size=13,color=LGRAY)
chain=[("01","DESIGN & BUILD","Modular fabrication + on-site install. Relocatable. \u22648 weeks.","ONE-TIME",GRAY),("02","INFRASTRUCTURE","Design, engineering, permits & licensing \u2014 fully managed.","ONE-TIME",GRAY),("03","OPERATE","Run day-to-day with network-level SLAs.","RECURRING",BLUE),("04","SERVICE LAYERS","Retail \u00b7 F&B \u00b7 advertising \u00b7 digital \u2014 income per stop, per year.","RECURRING",BLUE)]
for i,(n,t,b,tag,tc) in enumerate(chain):
    x=0.6+i*3.06; card(s,x,2.35,2.85,2.15,fill=(CARD2 if i==3 else CARD))
    tx(s,x+0.22,2.5,2.5,0.4,n,size=15,bold=True,color=BLUE,font=H)
    tx(s,x+0.22,2.9,2.55,0.45,t,size=12.5,bold=True,color=WHITE,font=H)
    tx(s,x+0.22,3.42,2.55,1.0,b,size=10.5,color=LGRAY)
    tx(s,x+0.22,4.16,2.5,0.3,tag,size=9.5,bold=True,color=tc,font=H)
card(s,0.6,4.75,12.13,0.98); tx(s,0.95,4.9,11.5,0.35,"THE REVENUE LAYER BEYOND ENERGY",size=12,bold=True,color=BLUE)
tx(s,0.95,5.24,11.6,0.5,"Non-energy income \u2014 retail, F&B, advertising and digital services (per stop, per year) \u2014 plus more charging revenue for the CPO through longer dwell.",size=12,color=LGRAY)
tx(s,0.6,5.98,12.1,0.4,"Scale  \u00b7  1 corridor \u2192 dozens of stops   \u00b7   1 national market \u2192 hundreds   \u00b7   each stop a recurring node that compounds.",size=12.5,bold=True,color=WHITE,font=H)
tx(s,0.6,6.52,12.1,0.4,"Delivered with a specialist partner ecosystem (construction \u00b7 F&B \u00b7 energy). Illustrative orders of magnitude \u2014 not exact figures, costs, or a costed proposal.",size=10.5,italic=True,color=GRAY)
s=sl(p); hdr(s,"Partnership Models")
tx(s,0.6,1.0,12,0.6,"Ways to Build the Network Together",size=26,bold=True,color=WHITE,font=H)
for i,(t,b) in enumerate([("Partner as CPO / Investor","Full asset control and network consistency; Ephemerall delivers turnkey infrastructure."),("Partner as Operator","Partner runs services with minimal capital; infrastructure under agreed terms."),("Shared Venture","Shared investment and risk, aligned incentives — balanced for market entry.")]):
    x=0.6+i*4.12; card(s,x,1.95,3.85,3.3); tx(s,x+0.3,2.2,3.3,0.7,t,size=16,bold=True,color=BLUE,font=H); tx(s,x+0.3,3.0,3.3,2.0,b,size=13,color=LGRAY)
s=sl(p); hdr(s,"Track Record")
tx(s,0.6,1.0,12,0.6,"Working With Leading Charging & Energy Players",size=25,bold=True,color=WHITE,font=H)
for i,(t,b) in enumerate([("EnBW","One of Europe's largest energy & fast-charging operators (Germany)."),("Wenea","Leading EV charging network in Spain."),("GreenV","EV charging infrastructure in Brazil — LATAM context.")]):
    x=0.6+i*4.12; card(s,x,1.95,3.85,2.3); tx(s,x+0.3,2.2,3.3,0.6,t,size=20,bold=True,color=WHITE,font=H); tx(s,x+0.3,2.9,3.3,1.2,b,size=12.5,color=LGRAY)
card(s,0.6,4.55,12.13,1.5); tx(s,1.0,4.8,11.3,1.1,"Active pipeline: 5 countries · 80+ locations · first deployments in under 6 months. Global presence across Spain (HQ), Portugal, France, Germany, England, USA, Mexico and Brazil — and expanding.",size=14,color=LGRAY)
s=sl(p); hdr(s,"Why Asia-Pacific, Why Now")
tx(s,0.6,1.0,12,0.6,"The Window Is Open",size=26,bold=True,color=WHITE,font=H)
for i,(t,b) in enumerate([("Networks are scaling now","Charging infrastructure is being built at pace across APAC — services are the natural next layer."),("Experience is the differentiator","As range grows, stops become optional. Locations that offer services capture the traffic."),("First-mover advantage","The service layer at charging stations is still largely unclaimed in most APAC markets.")]):
    yy=1.9+i*1.5; c=s.shapes.add_shape(MSO_SHAPE.OVAL,I(0.7),I(yy),I(0.5),I(0.5)); c.fill.solid(); c.fill.fore_color.rgb=BLUE; c.line.fill.background(); c.shadow.inherit=False
    tx(s,0.7,yy-0.02,0.5,0.5,str(i+1),size=16,bold=True,color=WHITE,align=PP_ALIGN.CENTER,anchor=MSO_ANCHOR.MIDDLE,font=H)
    tx(s,1.45,yy-0.05,11,0.45,t,size=17,bold=True,color=WHITE,font=H); tx(s,1.45,yy+0.42,11,0.9,b,size=13,color=LGRAY)
o2=os.path.join(DECKS,"20260724_EE_APAC_Partner_Briefing_v4.pptx"); p.save(o2)
print("OK amazon slides + apac slides guardados v3")
