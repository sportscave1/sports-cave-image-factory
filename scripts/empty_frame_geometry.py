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


def _coarse_opening(gray, ratio, corners):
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


def inner_opening(gray, points):
    """Refine a valid coarse quad without introducing a new review state.

    The strongest contrast can be the wall/rail transition. Follow a second
    continuous edge *inside* the rail instead. Work in the local coordinates
    of each side so a receding rail need not be parallel to its outer edge.
    """
    q = np.asarray(points, dtype=float)
    edges = np.roll(q, -1, axis=0) - q
    lengths = np.linalg.norm(edges, axis=1)
    short = min(lengths)
    band = short * .082
    if band < 4:
        return points
    pad = int(np.ceil(band)) + 2
    x, y = np.maximum(q.min(axis=0).astype(int)-pad, 0)
    right, bottom = q.max(axis=0).astype(int)+pad
    roi = gray[y:bottom, x:right]
    detector = cv.createLineSegmentDetector(cv.LSD_REFINE_NONE)
    # Also propose edges at a softer scale to join separated highlights.
    # All contrast checks still sample the untouched room.
    segments = [detector.detect(view)[0] for view in (roi, cv.GaussianBlur(roi,(5,5),1))]
    found = [lines for lines in segments if lines is not None]
    if not found:
        return points
    lines = np.concatenate(found).reshape(-1, 2, 2) + [x, y]
    sides = []
    for origin, edge, length in zip(q, edges, lengths):
        tangent = edge / length
        normal = np.array([-tangent[1], tangent[0]])
        along = (lines-origin) @ tangent
        offset = (lines-origin) @ normal
        span = np.abs(along[:, 1]-along[:, 0])
        plausible = ((span > .51*length) & (along.min(axis=1) < .38*length)
                     & (along.max(axis=1) > .62*length)
                     & (np.abs(offset).max(axis=1) < band))
        chosen = (0., origin, edge)
        for segment, distance in zip(along[plausible], offset[plausible]):
            slope = (distance[1]-distance[0])/(segment[1]-segment[0])
            ends = distance[0]+slope*(np.array([0.,length])-segment[0])
            # Never expand onto the moulding or chase an oblique reflection.
            if (ends.min() < -1.5 or ends.max() > band or abs(slope) > .035
                    or ends.mean() < max(2.,short*.006) or ends.mean() <= chosen[0]):
                continue
            start = origin + normal*ends[0]
            vector = edge + normal*(ends[1]-ends[0])
            samples = start + np.linspace(.09,.91,96)[:,None]*vector
            def sample(d):
                return cv.remap(gray, np.float32(samples+normal*d).reshape(1,-1,2),
                                None, cv.INTER_LINEAR).ravel().astype(float)
            # A substantial dark strip and a coherent signed transition across
            # the full side distinguish a bevel from a short window highlight.
            rail = np.median([sample(-ends.mean()*f) for f in (.25,.5,.75)],axis=0)
            contrast = sample(1.25)-sample(-1.25)
            if (np.mean(rail < 85) >= .80 and
                    max(np.mean(contrast > 5),np.mean(contrast < -5)) >= .65):
                chosen = (ends.mean(),start,vector)
        _, start, vector = chosen
        sides.append(np.cross(np.r_[start,1.],np.r_[start+vector,1.]))
    intersections = np.cross(np.roll(sides,1,axis=0),sides)
    if np.any(np.abs(intersections[:,2]) < 1e-6):
        return points
    refined = intersections[:,:2]/intersections[:,2,None]
    if (not cv.isContourConvex(np.float32(refined)) or
            np.linalg.norm(refined-q,axis=1).max() > 1.5*band):
        return points
    return refined.round(2)


def locate(gray, ratio, corners):
    points = _coarse_opening(gray, ratio, corners)
    if points is None:
        return None
    try:
        return inner_opening(gray, points)
    except (cv.error, AttributeError):
        # Optional refinement must not prevent placement on older CV builds.
        return points
