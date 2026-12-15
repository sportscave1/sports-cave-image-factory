"""Locate one empty pane when a thin bevel breaks the ordinary edge fit."""
import cv2 as cv
import numpy as np


def thin_frame(gray, ratio, corners):
    h,w = gray.shape
    size = min(h,w)
    fits = []
    for level in (12,16,20,24,28,32,36):
        contours = cv.findContours(np.uint8(gray <= level),cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)[0]
        for contour in contours:
            area = cv.contourArea(contour)
            if not .08*w*h < area < .78*w*h:
                continue
            q = cv.approxPolyDP(cv.convexHull(contour),size*.009,True).reshape(-1,2)
            if len(q)!=4 or area < .965*cv.contourArea(q):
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
            if np.min((support & contrast).mean(axis=1)) < .68:
                continue
            fits.append((level,q))
    if len(set(k for k,q in fits))<3:
        return None
    points = np.stack([q for k,q in fits])
    if np.ptp(points,axis=0).max()>size*.006:
        return None
    q=np.median(points,axis=0)
    return q if corners.geometry(q,gray.shape,ratio) else None
