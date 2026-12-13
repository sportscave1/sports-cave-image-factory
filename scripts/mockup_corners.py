"""Measure the inside of a dark frame. Local Windows companion dependency only."""
import cv2 as cv
import numpy as np


def geometry(points, shape, ratio):
    h, w = shape[:2]
    p = np.float32(points)
    if p.shape != (4, 2) or not np.isfinite(p).all() or (p < 1).any() or (p >= [w-1, h-1]).any():
        return False
    if not cv.isContourConvex(p) or cv.contourArea(p, oriented=True) < w*h*.07:
        return False
    edges = np.roll(p, -1, axis=0) - p
    lengths = np.linalg.norm(edges, axis=1)
    top, right, bottom, left = edges / lengths[:, None]
    aspect = (lengths[0]+lengths[2])/(lengths[1]+lengths[3])
    return (min(top[0], right[1], -bottom[0], -left[1]) > .89
            and .67 < aspect/ratio < 1.32 and np.min(lengths / np.roll(lengths, 2)) > .55)


def _sample(gray, xy):
    return cv.remap(gray, xy.astype(np.float32), None, cv.INTER_LINEAR,
                    borderMode=cv.BORDER_REPLICATE).astype(float)


def _boundary(gray, start, end, band):
    """Fit a long edge across the middle 86%, excluding mitres and corners."""
    delta = end - start
    normal = np.array([-delta[1], delta[0]]) / np.linalg.norm(delta)
    base = start + np.linspace(.07, .93, 96)[:, None] * delta
    offsets = np.arange(-band, 2*band+1, .5)
    strip = _sample(gray, base[:, None] + offsets[None, :, None]*normal)
    # Strong continuous contrast across the edge, insensitive to glass highlights.
    diff = strip[:, 4:] - strip[:, :-4]
    strength = np.abs(np.median(diff, axis=0))
    x = offsets[2:-2]
    idx = np.argmax(strength * (np.abs(x) <= band*.66))
    if strength[idx] < 5:
        return None
    # The inside bevel often casts a narrow near-black rim. Follow its glass
    # edge where it is visible instead of covering the bevel with the print.
    rim = np.median(strip[:, idx+3:idx+6])
    if rim < 12:
        second = np.median(diff, axis=0) * ((x > x[idx]+1.5) & (x <= x[idx]+band))
        if second.max() > 6:
            idx = np.argmax(second)
    peak = np.argmax(np.abs(diff) * (np.abs(x-x[idx]) <= 2.5), axis=1)
    good = np.abs(diff[np.arange(len(peak)), peak]) > 4
    if good.mean() < .72:
        return None
    fitted = (base + x[peak, None]*normal)[good]
    vx, vy, px, py = cv.fitLine(np.float32(fitted), cv.DIST_HUBER, 0, .01, .01).ravel()
    return np.array([vy, -vx, vx*py - vy*px])


def detect(gray, ratio):
    # Fine highlights break the long bevel into open contours. Join only
    # tiny gaps for discovery; always fit and validate on the original pixels.
    candidates = _candidates(gray, ratio, False)
    if not candidates:
        candidates = _candidates(gray, ratio, True)
    if not candidates:
        # Specular highlights can split even a closed edge map. The black
        # opening must agree at multiple levels before accepting this fallback.
        candidates = _candidates(gray, ratio, False, dark=True)
        if len(candidates) < 2:
            return None
    band = max(6, round(min(gray.shape)*.014))
    if not candidates or any(np.abs(candidates[0]-q).max() > band for q in candidates):
        return None
    points = np.median(candidates, axis=0).round(2)
    return points if geometry(points, gray.shape, ratio) else None


def _candidates(gray, ratio, bridge, dark=False):
    h, w = gray.shape
    band = max(6, round(min(w, h)*.014))
    candidates = []
    seen = set()
    levels = (4, 8, 12, 16, 24, 32, 48) if dark else (10, 22, 45, 6, 70)
    for low in levels:
        if dark:
            edges = cv.threshold(gray, low, 255, cv.THRESH_BINARY_INV)[1]
        else:
            edges = cv.Canny(gray, low, low*2, L2gradient=True)
        if bridge:
            edges = cv.morphologyEx(edges, cv.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        contours = cv.findContours(edges, cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)[0]
        for contour in contours:
            if cv.contourArea(contour) < w*h*.08:
                continue
            poly = cv.approxPolyDP(cv.convexHull(contour), band*.6, True).reshape(-1, 2)
            if len(poly) != 4:
                continue
            p = np.roll(poly, -poly.sum(axis=1).argmin(), axis=0).astype(float)
            if not geometry(p, gray.shape, ratio) or (low if dark else None, p.tobytes()) in seen:
                continue
            seen.add((low if dark else None, p.tobytes()))
            lines = [_boundary(gray, p[i], p[(i+1)%4], band) for i in range(4)]
            if any(line is None for line in lines):
                continue
            q = np.cross(np.roll(lines, 1, axis=0), lines)
            if (abs(q[:, 2]) < 1e-5).any():
                continue
            q = q[:, :2] / q[:, 2:]
            if not geometry(q, gray.shape, ratio):
                continue
            centre = q.mean(axis=0)
            # Reject wall edges, the outer moulding, and bright or textured inserts.
            grid = np.linspace(.14, .86, 24)
            rows = q[0] + grid[:, None]*(q[3]-q[0])
            ends = q[1] + grid[:, None]*(q[2]-q[1])
            inner = _sample(gray, rows[:, None] + grid[None, :, None]*(ends-rows)[:, None])
            if np.median(inner) > 54 or np.percentile(inner, 90) > 98:
                continue
            sides = q[:, None] + grid[None, :, None]*(np.roll(q, -1, axis=0)-q)[:, None]
            vectors = (sides-centre) / np.linalg.norm(sides-centre, axis=2, keepdims=True)
            # On a receding frame the far rail may be narrower than one
            # sample offset. Require dark support along each of the four rails.
            offsets = (.35, .55, .86) if dark else (.86,)
            rails = [np.median(_sample(gray, sides + vectors*band*d), axis=1) for d in offsets]
            if np.median(rails, axis=0).max() > 110:
                continue
            candidates.append(q)
    return candidates


def adjust(path, ratio, number, points=None):
    """Review only on the local desktop, with no artwork or credentials in web content."""
    import tkinter as tk
    from PIL import Image, ImageTk
    root = tk.Tk()
    root.title(f'Mockup Studio • Check glass corners • Room {number}')
    with Image.open(path) as original:
        width, height = original.size
        scale = min(1., (root.winfo_screenwidth()-120)/width, (root.winfo_screenheight()-270)/height)
        photo = ImageTk.PhotoImage(original.resize((round(width*scale), round(height*scale))))
    hint = tk.StringVar(value='Click inner corners clockwise from top left. Drag to adjust. Right-click to undo.')
    tk.Label(root, textvariable=hint, pady=10).pack()
    canvas = tk.Canvas(root, width=photo.width(), height=photo.height(), highlightthickness=0, cursor='crosshair')
    canvas.pack(side='bottom')
    canvas.create_image(0, 0, anchor='nw', image=photo)
    handles = [] if points is None else (points*scale).tolist()
    selected = None
    result = None

    def draw():
        canvas.delete('guide')
        if len(handles) > 1:
            xy = sum(handles + handles[:int(len(handles) == 4)], [])
            canvas.create_line(*xy, fill='#58f3ec', width=1, tags='guide')
        for x, y in handles:
            canvas.create_oval(x-5, y-5, x+5, y+5, outline='#58f3ec', width=2, tags='guide')

    def click(e):
        nonlocal selected
        if len(handles) < 4:
            selected = len(handles)
            handles.append([e.x, e.y])
        else:
            selected = np.linalg.norm(np.array(handles)-[e.x, e.y], axis=1).argmin()
        draw()

    def drag(e):
        if selected is not None and selected < len(handles):
            handles[selected] = [e.x, e.y]
            draw()

    def accept():
        nonlocal result
        q = np.array(handles)/scale
        if not geometry(q, (height, width), ratio):
            hint.set('Check the four corners and the print orientation. Start at the top left.')
            return
        result = q.round(2)
        root.destroy()

    canvas.bind('<Button-1>', click)
    canvas.bind('<B1-Motion>', drag)
    canvas.bind('<Button-3>', lambda e: (handles and handles.pop(), draw()))
    tk.Button(root, text='Use these corners in Photoshop', command=accept, pady=8).pack(side='top')
    root.bind('<Return>', lambda event: accept())
    draw()
    root.lift()
    root.mainloop()
    return result
