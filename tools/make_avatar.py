import numpy as np, math, sys
from PIL import Image, ImageDraw, ImageFilter
N=1024; SS=3
rng=np.random.default_rng(7)
def bg(cx,cy,r,deep=(14,62,214),pale=(206,214,232)):
    y,x=np.mgrid[0:N,0:N]/N
    d=np.sqrt(((x-cx)/r)**2+((y-cy)/(r*0.9))**2)
    t=np.clip(1.15-d,0,1)**0.9; t=np.clip(t,0,1)
    # второй мягкий отсвет
    d2=np.sqrt((x-0.8)**2+(y-0.15)**2); t2=np.clip(1-d2/0.6,0,1)**2*0.25
    deep=np.array(deep); pale=np.array(pale)
    img=pale*(1-t[...,None])+deep*t[...,None]
    img=img*(1-t2[...,None])+np.array([140,170,235])*t2[...,None]
    img+=rng.normal(0,9,(N,N,1))  # зерно
    return Image.fromarray(np.clip(img,0,255).astype(np.uint8))
def glyph(arms, core=46, w=44):
    M=N*SS; im=Image.new("L",(M,M),0); d=ImageDraw.Draw(im); c=M/2
    for ang,ln,tip,wd in arms:
        a=math.radians(ang); ex=c+math.cos(a)*ln*SS; ey=c+math.sin(a)*ln*SS
        steps=120
        for i in range(steps+1):  # сужающийся луч
            f=i/steps; r=(wd*(1-0.8*f**0.8))*SS/2
            px=c+(ex-c)*f; py=c+(ey-c)*f
            d.ellipse([px-r,py-r,px+r,py+r],fill=255)
        if tip: d.ellipse([ex-tip*SS,ey-tip*SS,ex+tip*SS,ey+tip*SS],fill=255)
    d.ellipse([c-core*SS,c-core*SS,c+core*SS,c+core*SS],fill=255)
    return im.resize((N,N),Image.LANCZOS)
V={
 "a": ([(-90,250,34,40),(90,250,34,40),(0,250,34,40),(180,250,34,40),(-45,150,22,30),(135,150,22,30),(45,120,0,24),(-135,120,0,24)],50),
 "b": ([(-70,260,36,42),(20,215,30,40),(110,250,36,42),(200,205,30,40),(-160,140,0,26),(65,135,0,26)],48),
 "c": ([(-90,320,0,60),(90,320,0,60),(0,320,0,60),(180,320,0,60),(-45,130,0,30),(45,130,0,30),(135,130,0,30),(-135,130,0,30),(-58,250,30,0)],44),
}
for k,(arms,core) in [("c",V["c"])]:
    b=bg(0.44,0.52,0.7).convert("RGBA"); g=glyph(arms,core)
    glow=g.filter(ImageFilter.GaussianBlur(28)).point(lambda v:int(v*0.55))
    white=Image.new("RGBA",(N,N),(255,255,255,0))
    b=Image.alpha_composite(b,Image.merge("RGBA",(*[Image.new("L",(N,N),235)]*3,glow)))
    b=Image.alpha_composite(b,Image.merge("RGBA",(*[Image.new("L",(N,N),255)]*3,g)))
    b.convert("RGB").save(f"{sys.argv[1]}/avatar_{k}.png")
print("ok")

