import numpy as np, sys
from PIL import Image, ImageFilter
src=Image.open(r"C:\Users\otaev\AppData\Local\Temp\claude\3e9ae599eda7bb1e\2196e1aa-d4ce-4cb1-bbea-44993f60a18d\images\1.jpg").convert("RGB")
a=np.asarray(src).astype(np.float32)
# белизна: низкая насыщенность и высокая яркость
mx=a.max(2); mn=a.min(2)
white=np.clip(((mn-150)/80),0,1)  # фон 74,144,224 → mn≈74 → 0; белое → 1
H,W=white.shape; ray=white[:, W-12:W-6].max(1)>0.5; white[:, W-6:]=white[:, W-7:W-6]*ray[:,None]  # артефакт рамки справа
ys,xs=np.where(white>0.9)
cy,cx=245+43,245  # центр вспышки примерно
# центр по самой плотной точке
from PIL import Image as I
m=I.fromarray((white*255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(25))
ma=np.asarray(m); cy,cx=np.unravel_index(ma.argmax(),ma.shape)
half=int(min(cx+60, W-cx+15, cy+15, H-cy+60, 300))
half=290
can=np.zeros((2*half,2*half),np.float32)
x0,y0=cx-half,cy-half
sx0,sy0=max(0,x0),max(0,y0); sx1,sy1=min(W,x0+2*half),min(H,y0+2*half)
can[sy0-y0:sy1-y0, sx0-x0:sx1-x0]=white[sy0:sy1,sx0:sx1]
N=1024
mask=I.fromarray((can*255).astype(np.uint8)).resize((N,N),I.LANCZOS).filter(ImageFilter.GaussianBlur(1.2))
mask=np.asarray(mask).astype(np.float32)/255
mask=np.clip((mask-0.35)/0.3,0,1)[...,None]
rng=np.random.default_rng(3)
y,x=np.mgrid[0:N,0:N]/N
d=np.sqrt(((x-0.4)/0.62)**2+((y-0.55)/0.66)**2)
t=np.clip(1.05-d,0,1)**0.85
bg=np.array([214,220,234])*(1-t[...,None])+np.array([18,64,205])*t[...,None]+rng.normal(0,10,(N,N,1))
img=bg*(1-mask)+255*mask
I.fromarray(np.clip(img,0,255).astype(np.uint8)).save(sys.argv[1]+"/burst.png")
print(cx,cy,W,H)

