"""Measure a reflected Ads pane from the four rails, independent of glass colour."""
import cv2 as cv
import numpy as np

if __package__:
    from .empty_frame_geometry import inner_opening, thin_frame
else:
    from empty_frame_geometry import inner_opening, thin_frame


def _rail_lines(gray):
    """Pair long straight edges with darker moulding on their outside."""
    size = min(gray.shape)
    segments = cv.createLineSegmentDetector(cv.LSD_REFINE_NONE).detect(gray)[0]
    if segments is None:
        return [[], [], [], []]
    lines = segments.reshape(-1, 2, 2).astype(float)
    delta = lines[:, 1] - lines[:, 0]
    lengths = np.linalg.norm(delta, axis=1)
    long = lengths > .29*size
    lines, lengths, delta = lines[long], lengths[long], delta[long]
    sides = [[], [], [], []]
    for line, length, vector in zip(lines, lengths, delta):
        axis = int(abs(vector[1]) > abs(vector[0]))
        if abs(vector[axis]) < .90*length:
            continue
        if vector[axis] < 0:
            line, vector = line[::-1], -vector
        t = vector / length
        normal = np.array([-t[1], t[0]])
        along = (lines - line[0]) @ t
        offsets = (lines - line[0]) @ normal
        parallel = ((np.abs(offsets[:, 1]-offsets[:, 0]) < lengths*.045)
                    & (along.min(axis=1) < .19*length) & (along.max(axis=1) > .81*length))
        for sign in (1, -1):
            side = axis if sign == 1 else axis+2
            edge = line if sign == 1 else line[::-1]
            outside = -sign*offsets
            matches = parallel & (outside.min(axis=1) > size*.009) & (outside.max(axis=1) < size*.067)
            if not matches.any():
                continue
            # Sample the timber between the two edges, never the wall.
            width = outside[matches].mean(axis=1).min()
            sample = line[0] + np.linspace(.08, .92, 72)[:, None]*vector
            xy = sample[:, None] - sign*normal*width*np.array([.24,.48,.72])[:, None]
            rail = cv.remap(gray, np.float32(xy), None, cv.INTER_LINEAR)
            if np.mean(np.median(rail, axis=1) < 120) < .68:
                continue
            sides[side].append(edge)
    return sides


def _panes(gray, ratio, corners):
    sides = _rail_lines(gray)
    size = min(gray.shape)
    if any(not group or len(group) > 20 for group in sides):
        return []
    fits = []

    def meets(end, start):
        # A side reflection can split a horizontal edge. The adjacent
        # vertical must still terminate at the extrapolated intersection.
        dx, dy = abs(end-start)
        return dx <= size*.12 and dy <= size*.022 + dx*.21

    def join(edges):
        if len(edges) < 4:
            for edge in sides[len(edges)]:
                if edges and not meets(edges[-1][1], edge[0]):
                    continue
                join(edges+[edge])
            return
        if not meets(edges[-1][1], edges[0][0]):
            return
        a, b = np.array(edges).transpose(1, 0, 2)
        lines = np.cross(np.c_[a, np.ones(4)], np.c_[b, np.ones(4)])
        cross = np.cross(np.roll(lines, 1, axis=0), lines)
        if np.any(abs(cross[:, 2]) < 1.e-6):
            return
        q = cross[:, :2]/cross[:, 2:]
        if not corners.geometry(q, gray.shape, ratio) or q[:, 1].max() > gray.shape[0]*.86:
            return
        if (np.linalg.norm(q[[1,3]]-a[[1,3]], axis=1).max() > size*.022 or
                np.linalg.norm(q[[2,0]]-b[[1,3]], axis=1).max() > size*.022):
            return
        # A broken rail may extend to the corner. Never shrink a rail to
        # a vertical reflection inside the opening.
        if (max(a[0,0]-q[0,0], q[1,0]-b[0,0], q[2,0]-a[2,0], b[2,0]-q[3,0]) > size*.12 or
                max(q[0,0]-a[0,0], b[0,0]-q[1,0], a[2,0]-q[2,0], q[3,0]-b[2,0]) > size*.022):
            return
        # Allow a bright reflection on one side only. The centre must be
        # nearly black and the glass must occupy most of the opening.
        grid = np.linspace(.07, .93, 32)
        left = q[0] + grid[:, None]*(q[3]-q[0])
        right = q[1] + grid[:, None]*(q[2]-q[1])
        inside = corners._sample(gray, left[:, None]+grid[None,:,None]*(right-left)[:,None])
        if np.percentile(inside[9:-9,9:-9], 95) > 55 or np.mean(inside < 65) < .72:
            return
        fits.append(q)
    join([])
    return fits


def reflected_pane(gray, ratio, corners):
    # Require agreement across sampling scales. A second frame or any
    # materially different fit is a review case, never a reason to guess.
    h, w = gray.shape
    fits = []
    for scale in (1., .9, 1.15):
        view = gray if scale == 1 else cv.resize(gray, None, fx=scale, fy=scale,
                    interpolation=cv.INTER_AREA if scale < 1 else cv.INTER_CUBIC)
        options = _panes(view, ratio, corners)
        if not options:
            continue
        if np.ptp(options, axis=0).max() > min(h, w)*scale*.019:
            return None
        q = min(options, key=lambda p: cv.contourArea(np.float32(p)))
        fits.append((q+.5)*[w/view.shape[1], h/view.shape[0]]-.5)
    if len(fits) < 2 or np.ptp(fits, axis=0).max() > min(h,w)*.011:
        return None
    q = np.median(fits, axis=0).round(2)
    refined = inner_opening(gray, q)
    if np.max(abs(refined-q)) > .012*min(h, w):
        return None
    return refined if corners.geometry(refined, gray.shape, ratio) else None


def locate(gray, ratio, corners):
    points = corners.detect(gray, ratio)
    if points is None and hasattr(corners, 'recover_ad_glass'):
        points = corners.recover_ad_glass(gray, ratio)
    if points is None:
        points = thin_frame(gray, ratio, corners)
    if points is None:
        points = reflected_pane(gray, ratio, corners)
    return points


def verify_output(room, output, points):
    """JPEG noise alone must never count as placed artwork."""
    from PIL import Image
    with Image.open(room) as original, Image.open(output) as result:
        if result.format != 'JPEG' or result.size != (1024, 1024) or result.size != original.size:
            raise ValueError('Invalid ad output')
        before = np.asarray(original.convert('RGB'), dtype=np.int16)
        after = np.asarray(result.convert('RGB'), dtype=np.int16)
    mask = cv.fillConvexPoly(np.zeros(before.shape[:2], np.uint8), np.int32(np.round(points)), 1)
    margin = np.ones((13, 13), np.uint8)
    inside = cv.erode(mask, margin).astype(bool)
    outside = cv.dilate(mask, margin) == 0
    change = np.max(abs(after-before), axis=2)
    if np.mean(change[inside] > 24) < .015 or np.mean(change[outside] > 35) > .01:
        raise ValueError('Unverified print or changes outside the opening')
