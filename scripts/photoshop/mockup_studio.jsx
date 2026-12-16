// All paths point to private scratch copies. Never edit the original PSD.
(function (job) {
    var sid = stringIDToTypeID, cid = charIDToTypeID;
    var previous = app.documents.length ? app.activeDocument : null;
    var units = app.preferences.rulerUnits, dialogs = app.displayDialogs, doc;
    function target() {
        var ref = new ActionReference();
        ref.putEnumerated(cid("Lyr "), cid("Ordn"), cid("Trgt"));
        return ref;
    }
    function transform() {
        var more = executeActionGet(target()).getObjectValue(sid("smartObjectMore"));
        var list = more.getList(sid("nonAffineTransform")), points = [];
        for (var i = 0; i < 8; ++i) points.push(list.getDouble(i));
        return points;
    }
    function warpCorners(q) {
        // Photoshop may snap a near-affine quad to a parallelogram, putting
        // the entire closure error on bottom right. Split that error equally
        // between opposing pairs only within the original half-pixel budget.
        var fit = q.slice(0);
        for (var axis = 0; axis < 2; axis++) {
            var offset = (q[axis] + q[axis+4] - q[axis+2] - q[axis+6]) / 4;
            if (!isFinite(offset) || Math.abs(offset) >= 0.5) return q;
            fit[axis] -= offset;
            fit[axis+2] += offset;
            fit[axis+4] -= offset;
            fit[axis+6] += offset;
        }
        return fit;
    }
    function pixels(values) {
        var list = new ActionList();
        for (var i = 0; i < values.length; ++i) list.putUnitDouble(cid("#Pxl"), values[i]);
        return list;
    }
    try {
        app.displayDialogs = DialogModes.NO;
        app.preferences.rulerUnits = Units.PIXELS;
        doc = app.open(new File(job.room));
        var place = new ActionDescriptor();
        place.putPath(cid("null"), new File(job.source));
        executeAction(cid("Plc "), place, DialogModes.NO);
        var before = transform(), warp = new ActionDescriptor();
        warp.putReference(cid("null"), target());
        warp.putList(sid("rectangle"), pixels([before[0],before[1],before[4],before[5]]));
        warp.putList(sid("quadrilateral"), pixels(warpCorners(job.corners)));
        executeAction(cid("Trnf"), warp, DialogModes.NO);
        var after = transform();
        for (var i = 0; i < 8; i++) {
            if (!isFinite(job.corners[i]) || !isFinite(after[i]) || Math.abs(after[i]-job.corners[i]) > 0.5) {
                // A completed rejection must release the dispatcher lease.
                // The host accepts only "aligned" with a verified JPEG.
                return "misaligned";
            }
        }
        doc.activeLayer.blendMode = BlendMode.LIGHTEN;
        if (doc.activeLayer.blendMode !== BlendMode.LIGHTEN) throw Error("Blend failed");
        doc.flatten();
        if (doc.colorProfileType !== ColorProfile.NONE && doc.colorProfileName !== "sRGB IEC61966-2.1")
            doc.convertProfile("sRGB IEC61966-2.1", Intent.RELATIVECOLORIMETRIC, true, false);
        var options = new JPEGSaveOptions();
        options.quality = 12;
        options.embedColorProfile = true;
        doc.saveAs(new File(job.output), options, true, Extension.LOWERCASE);
        return "aligned";
    } finally {
        try {
            if (doc) doc.close(SaveOptions.DONOTSAVECHANGES);
        } finally {
            app.preferences.rulerUnits = units;
            app.displayDialogs = dialogs;
            if (previous) app.activeDocument = previous;
        }
    }
})(StudioJob);
