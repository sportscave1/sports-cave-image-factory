"""Locate one empty pane when a thin bevel breaks the ordinary edge fit."""
import cv2 as cv
import numpy as np


def thin_frame(gray, ratio, corners):
    h,w = gray.shape
    size = min(h,w)
    fits = []
    corrected = []
    for level in (12,16,20,24,28,32,36):
        contours = cv.findContours(np.uint8(gray <= level),cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)[0]
        for contour in contours:
            area = cv.contourArea(contour)
            if not .08*w*h < area < .78*w*h:
                continue
            q = cv.approxPolyDP(cv.convexHull(contour),size*.009,True).reshape(-1,2)
            if len(q)!=4 or area < .92*cv.contourArea(q):
                continue
            q = np.roll(q,-q.sum(axis=1).argmin(),axis=0).astype(float)
            if not corners.geometry(q,gray.shape,ratio):
                continue
            edges = np.roll(q,-1,axis=0)-q
            outward = edges[:,[1,0]]*[1,-1]/np.linalg.norm(edges,axis=1)[:,None]
            samples = q[:,None]+edges[:,None]*np.linspace(.08,.92,80)[None,:,None]
            # Each side must have a dark rail outside the opening, with
            # sustained contrast to the pane. Exclude a plain black rectangle.
            offsets = np.arange(-6,10)*size/1254
            strip = np.stack([corners._sample(gray,samples+outward[:,None]*d) for d in offsets])
            pane = np.median(strip[:5],axis=0)
            rim = strip[7:13]
            support = ((rim>8)&(rim<100)).sum(axis=0)>=2
            contrast = (rim.max(axis=0)-pane)>9
            repaired=False
            agreement=(support & contrast).mean(axis=1)
            if np.count_nonzero(agreement>=.68)>=3:
                # A reflected window can be brighter than the far black rail.
                # Require a continuous dark trough between glass and bevel.
                side=int(np.median(strip[0:2],axis=(0,2)).argmax())
                profile=np.median(strip[:,side],axis=1)
                inner=np.stack([corners._sample(gray,samples[side:side+1]+outward[side]*d*size/1254)[0]
                                for d in range(-12,1)])
                edge=np.argmax(np.median(inner[:-1]-inner[1:],axis=1))
                if (4<=edge<=9 and np.mean(inner[edge-2]-inner[edge+1]>10)>.75
                        and np.median(inner[edge+1:edge+4])<10 and profile[7:11].max()>30):
                    q[[side,(side+1)%4]] += outward[side]*(edge-11.5)*size/1254
                    agreement[side]=1
                    repaired=True
            if not repaired and area < .965*cv.contourArea(np.float32(q)):
                continue
            if np.min(agreement) < .68:
                continue
            fits.append((level,q))
            if repaired:
                corrected.append((level,q))
    if len(set(k for k,q in corrected))>=3:
        centre=np.median([q for k,q in corrected],axis=0)
        if any(np.max(np.abs(q-centre))>size*.016 for k,q in fits):
            return None
        fits=corrected
    if len(set(k for k,q in fits))<3:
        return None
    points = np.stack([q for k,q in fits])
    if np.ptp(points,axis=0).max()>size*.006:
        return None
    q=np.median(points,axis=0)
    return q if corners.geometry(q,gray.shape,ratio) else None


def locate(gray, ratio, corners):
    # Existing contour routines require 7–8% of their input area. A1 at
    # real room scale may occupy less. Use a padded crop for measurement
    # only and return the original unscaled image coordinates.
    def measure(view):
        points=corners.detect(view,ratio)
        if points is None:
            points=thin_frame(view,ratio,corners)
        if points is None and hasattr(corners,'recover_ad_glass'):
            points=corners.recover_ad_glass(view,ratio)
        return points
    points=measure(gray)
    if points is not None and corners.geometry(points,gray.shape,ratio):
        return points
    h,w=gray.shape
    options=[]
    for contour in cv.findContours(np.uint8(gray<38),cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)[0]:
        area=cv.contourArea(contour)
        if not .023*w*h < area < .13*w*h:
            continue
        x,y,bw,bh=cv.boundingRect(contour)
        if area < .60*bw*bh or min(x,y,w-x-bw,h-y-bh)<5:
            continue
        margin=round(max(bw,bh)*.27)
        left,top=max(0,x-margin),max(0,y-margin)
        view=gray[top:y+bh+margin,left:x+bw+margin]
        q=measure(view)
        if q is None and max(view.shape)<=1500:
            # Resolve a narrow reflected edge at two sampling scales.
            fits=[]
            for scale in (1.5,2.0):
                sample=cv.resize(view,None,fx=scale,fy=scale,interpolation=cv.INTER_CUBIC)
                fit=thin_frame(sample,ratio,corners)
                if fit is not None:
                    fits.append((fit+.5)*[view.shape[1]/sample.shape[1],view.shape[0]/sample.shape[0]]-.5)
            if len(fits)==2 and np.max(np.abs(fits[0]-fits[1]))<=max(3,min(view.shape)*.006):
                q=np.mean(fits,axis=0)
        if q is None or not corners.geometry(q,view.shape,ratio):
            continue
        if not .70 < cv.contourArea(np.float32(q))/area < 1.20:
            continue
        options.append(q+[left,top])
    return options[0] if len(options)==1 else None
