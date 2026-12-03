import os, glob
BASE=next((c for c in glob.glob("/sessions/*/mnt/*BUSINESS UNITS/01.01_EPHEMERALL ENERGY") if os.path.isdir(c)),None); assert BASE
MK=os.path.join(BASE,"01.01.07_Marketing & Proof"); DECKS=os.path.join(MK,"Decks & One-Pagers"); WV=os.path.join(MK,"Web","Visuals Web")
IMG=lambda n: os.path.join(WV,n)
from pptx import Presentation
from pptx.util import Inches as I, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
DARK=RGBColor(0x1A,0x1A,0x2E); BLUE=RGBColor(0x4E,0xAD,0xEA); WHITE=RGBColor(0xFF,0xFF,0xFF)
GRAY=RGBColor(0x8A,0x87,0xA0); LGRAY=RGBColor(0xC7,0xC5,0xD0); CARD=RGBColor(0x24,0x24,0x3C); CARD2=RGBColor(0x14,0x2A,0x40)
H="Georgia"; B="Calibri"
p=Presentation(); p.slide_width=I(13.333); p.slide_height=I(7.5)
def sl():
    s=p.slides.add_slide(p.slide_layouts[6]); s.background.fill.solid(); s.background.fill.fore_color.rgb=DARK; return s
def tx(s,x,y,w,h,runs,size=14,color=LGRAY,bold=False,italic=False,align=PP_ALIGN.LEFT,font=B,anchor=MSO_ANCHOR.TOP,sp=6):
    tb=s.shapes.add_textbox(I(x),I(y),I(w),I(h)); tf=tb.text_frame; tf.word_wrap=True; tf.vertical_anchor=anchor
    if isinstance(runs,str): runs=[runs]
    for i,ln in enumerate(runs):
        pa=tf.paragraphs[0] if i==0 else tf.add_paragraph(); pa.alignment=align; pa.space_after=Pt(sp)
        r=pa.add_run(); r.text=ln; f=r.font; f.size=Pt(size); f.bold=bold; f.italic=italic; f.name=font; f.color.rgb=color
def card(s,x,y,w,h,fill=CARD):
    sh=s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,I(x),I(y),I(w),I(h)); sh.fill.solid(); sh.fill.fore_color.rgb=fill; sh.line.fill.background(); sh.shadow.inherit=False
def kick(s,t): tx(s,0.6,0.55,10,0.35,t,size=12,color=BLUE,bold=True,font=B)
def pic(s,path,x,y,w,h=None):
    try: s.shapes.add_picture(path,I(x),I(y),width=I(w),height=(I(h) if h else None))
    except Exception as e: print("img",os.path.basename(path),e)

def pic_cover(s,path,x,y,w,h):
    from PIL import Image as _Im
    try:
        iw,ih=_Im.open(path).size; ar_i=iw/ih; ar_b=w/h
        pic=s.shapes.add_picture(path,I(x),I(y),width=I(w),height=I(h))
        if ar_i>ar_b:
            crop=(1-ar_b/ar_i)/2; pic.crop_left=crop; pic.crop_right=crop
        else:
            crop=(1-ar_i/ar_b)/2; pic.crop_top=crop; pic.crop_bottom=crop
    except Exception as e: print("img",os.path.basename(path),e)

# S1 HERO
s=sl()
pic_cover(s,IMG("City Solution.jpeg"),6.6,0,6.73,7.5)
card(s,0,0,7.0,7.5,fill=DARK)
tx(s,0.7,0.6,6,0.35,"EPHEMERALL ENERGY",size=14,bold=True,color=WHITE,font=H)
tx(s,0.7,2.2,6.0,2.4,"We create spaces where charging stops feeling like waiting.",size=34,bold=True,color=WHITE,font=H)
tx(s,0.7,4.7,6.0,1.4,"We design, build and operate amenity spaces tailored to each CPO — every station with its own character, its own experience, and the personality of your brand.",size=14,color=LGRAY)
tx(s,0.7,6.5,6,0.4,"Europe · United States · Latin America",size=12,color=BLUE,bold=True)
# S2 Vision
s=sl(); kick(s,"OUR VISION")
tx(s,0.6,1.0,12,0.9,"EV charging isn't a chore. It's a pause.",size=32,bold=True,color=WHITE,font=H)
tx(s,0.6,2.1,12,1.2,"Every minute a driver spends at a charging station is an opportunity — to rest, grab a coffee, work for ten minutes, and get back on the road with more energy than they arrived with.",size=16,color=LGRAY)
tx(s,0.6,3.7,12,1.8,"At Ephemerall Energy we design that opportunity. We build and operate EV charging spaces that don't just deliver kilowatts — they deliver experience. Modular, relocatable and turnkey, so the CPO can focus on running and growing the network, without carrying the weight of construction or day-to-day operations.",size=16,color=LGRAY)
# S3 Problem
s=sl(); kick(s,"THE OPPORTUNITY")
tx(s,0.6,1.0,12,0.7,"The Market Moves Faster Than Construction",size=28,bold=True,color=WHITE,font=H)
for i,(t,b) in enumerate([("For the driver","Clean, safe places with decent coffee and proper restrooms. Charging time that feels well spent, not lost."),("For the CPO","Scale the network fast, in locations that change — without sinking capex into permanent buildings that take two years to open."),("For land & city","The best location today may not be best in five years. Infrastructure has to adapt and move with demand.")]):
    x=0.6+i*4.12; card(s,x,2.0,3.85,3.5); tx(s,x+0.3,2.3,3.3,0.5,t,size=16,bold=True,color=BLUE,font=H); tx(s,x+0.3,3.0,3.3,2.3,b,size=13.5,color=LGRAY)
# S4 Turnkey lifecycle
s=sl(); kick(s,"TURNKEY")
tx(s,0.6,1.0,12,0.7,"One Point of Contact, From Concept to Operational Space",size=25,bold=True,color=WHITE,font=H)
for i,(t,b) in enumerate([("1 · Bespoke design & concept","Every station designed around its site, audience and the operator's brand — never the same module everywhere."),("2 · Permits & licensing","End-to-end zoning, planning and environmental permits with local authorities in every market."),("3 · Civil works & construction","Reversible foundations, site works, modular buildings, access and signage — a plot becomes a charging space."),("4 · Operations & services","Maintenance, cleaning, customer service and commercial management of amenities, F&B and retail on site.")]):
    x=0.6+(i%2)*6.15; y=2.0+(i//2)*1.85; card(s,x,y,5.85,1.6); tx(s,x+0.3,y+0.18,5.3,0.5,t,size=14,bold=True,color=BLUE); tx(s,x+0.3,y+0.68,5.3,0.8,b,size=12,color=LGRAY)
# S5 Co-creation + includes + image
s=sl(); kick(s,"CO-CREATION")
tx(s,0.6,1.0,12.1,0.7,"We Don't Ship a Product Off the Shelf. We Co-Create.",size=25,bold=True,color=WHITE,font=H)
tx(s,0.6,1.9,6.0,2.2,"Every space is designed with the CPO — aligned with their brand, tone and the experience they want to deliver. And we operate it ourselves, as a natural extension of that brand. The result is a place drivers want to come back to: the station they choose, not the one they settle for.",size=14,color=LGRAY)
tx(s,0.6,4.25,6.0,0.4,"What the space includes",size=15,bold=True,color=BLUE,font=H)
tx(s,0.6,4.75,6.0,2.2,["· Café and food service","· Quick retail and next-generation vending","· Premium restrooms and rest areas","· Work and video-call spaces","· Outdoor areas with shade, lighting and security"],size=13,color=LGRAY,sp=7)
pic(s,IMG("Interurban_Small_Lounge.jpg"),6.9,1.9,5.85)
tx(s,6.9,5.15,5.85,0.4,"A destination — not a technical stop.",size=12,italic=True,color=GRAY,align=PP_ALIGN.CENTER)
# S6 Modular
s=sl(); kick(s,"MODEL")
tx(s,0.6,1.0,12,0.7,"Modular. Relocatable. Revenue-Generating From Month One.",size=25,bold=True,color=WHITE,font=H)
tx(s,0.6,1.95,6.0,3.0,"Assembled in weeks, not years — and disassembled or relocated when market or site conditions change. That's not a limitation: it's the right answer for a sector where charging networks, mobility patterns and energy prices shift every quarter.",size=15,color=LGRAY)
pic(s,IMG("Off-grid.png"),6.9,1.95,5.85)
# S7 Who it's for
s=sl(); kick(s,"WHO IT'S FOR")
tx(s,0.6,1.0,12,0.7,"Three Audiences, One Platform",size=28,bold=True,color=WHITE,font=H)
for i,(t,b) in enumerate([("For the EV driver","A clean, well-kept space with real services and a consistent experience wherever you charge. Designed by people who also stop to charge."),("For the CPO","Your charging network, free of real-estate CAPEX and space operations. You deliver the kilowatts; we deliver the place — with your brand, on your terms."),("For investors & landowners","Pre-structured projects that turn well-located plots into mobility hubs with multiple revenue streams.")]):
    x=0.6+i*4.12; card(s,x,2.0,3.85,3.6,fill=CARD if i!=1 else CARD2); tx(s,x+0.3,2.3,3.3,0.6,t,size=16,bold=True,color=BLUE,font=H); tx(s,x+0.3,3.05,3.3,2.4,b,size=13,color=LGRAY)
# S8 Process
s=sl(); kick(s,"HOW WE WORK")
tx(s,0.6,1.0,12,0.7,"The Process, Step by Step",size=28,bold=True,color=WHITE,font=H)
steps=[("Site analysis","Zoning, commercial and traffic feasibility."),("Design & concept","Preliminary project, space identity and business case, co-designed with the CPO."),("Permits","End-to-end management with local authorities."),("Construction & fit-out","Civil works, modular construction, on-site assembly."),("Operations","Full space management, maintenance, retail, F&B and customer service.")]
for i,(t,b) in enumerate(steps):
    yy=2.0+i*0.95; c=s.shapes.add_shape(MSO_SHAPE.OVAL,I(0.7),I(yy),I(0.5),I(0.5)); c.fill.solid(); c.fill.fore_color.rgb=BLUE; c.line.fill.background(); c.shadow.inherit=False
    tx(s,0.7,yy-0.02,0.5,0.5,str(i+1),size=15,bold=True,color=WHITE,align=PP_ALIGN.CENTER,anchor=MSO_ANCHOR.MIDDLE,font=H)
    tx(s,1.45,yy-0.05,3.0,0.55,t,size=15,bold=True,color=WHITE,anchor=MSO_ANCHOR.MIDDLE)
    tx(s,4.6,yy-0.05,8.0,0.55,b,size=13,color=LGRAY,anchor=MSO_ANCHOR.MIDDLE)
# S9 Part of group
s=sl(); kick(s,"THE GROUP")
tx(s,0.6,1.1,12,0.7,"A Division of Ephemerall Group",size=28,bold=True,color=WHITE,font=H)
tx(s,0.6,2.1,12,1.6,"Ephemerall Energy is part of Ephemerall Group — a specialist in turnkey ephemeral infrastructure: padel, fan zones, retail & F&B, real estate. Each division feeds capability into the others. When a charging space needs a food market, a brand activation or a designed retail area, the answer is already inside the group.",size=16,color=LGRAY)
tx(s,0.6,4.0,12,0.5,"Projects · Padel · Fan Zone · Energy · Real Estate · Events",size=15,bold=True,color=BLUE,align=PP_ALIGN.CENTER,font=H)
tx(s,0.6,5.0,12,0.6,"Active across Europe, the United States and Latin America — with a team that adapts concept, permitting and operations to each market.",size=14,italic=True,color=LGRAY,align=PP_ALIGN.CENTER)
# S10 CTA
s=sl()
tx(s,0.9,1.5,11.5,1.6,"Got a charging network to scale, a well-located site, or capital to invest in EV mobility?",size=30,bold=True,color=WHITE,font=H)
tx(s,0.9,3.6,11.5,0.6,"Tell us about it. Within 48 hours we'll come back with a first feasibility view.",size=17,color=BLUE)
tx(s,0.9,5.6,12,0.4,"Benjamin Bartsch · Managing Director, Ephemerall Energy",size=14,bold=True,color=WHITE)
tx(s,0.9,6.05,12,0.4,"b.bartsch@ephemerallgroup.com · +34 660 588 816 · www.ephemerallgroup.com",size=12,color=GRAY)
out=os.path.join(DECKS,"20260724_Ephemerall_Energy_Pitch_Web_EN_v1.pptx")
p.save(out); print("GUARDADO:",os.path.basename(out),"| slides:",len(p.slides._sldIdLst),"| MB:",round(os.path.getsize(out)/1e6,2))
