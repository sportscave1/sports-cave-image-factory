// Only the host's temporary copy is opened. Existing documents stay untouched.
(function (file) {
    var prior = app.documents.length ? app.activeDocument : null;
    var count = app.documents.length, doc = null, dialogs = app.displayDialogs;
    try {
        app.displayDialogs = DialogModes.NO;
        var opened = app.open(file);
        if (app.documents.length !== count + 1) return "unexpected document";
        doc = opened;
        var number = doc.artLayers.getByName("SC_EDITION_NUMBER");
        var plaque = doc.artLayers.getByName("SC_EDITION_PLAQUE");
        if (!plaque.visible || plaque.kind !== LayerKind.SMARTOBJECT ||
            !number.visible || number.kind !== LayerKind.TEXT ||
            !/^[0-9]+\s*\/\s*[0-9]+$/.test(number.textItem.contents)) return "missing badge";
        var p = plaque.bounds, n = number.bounds;
        for (var i = 0; i < 4; ++i) {
            var edge = p[i].as("px"), text = n[i].as("px");
            var extent = (i % 2 ? doc.height : doc.width).as("px");
            if (edge < 0 || edge > extent || (i < 2 ? text < edge : text > edge))
                return "badge outside bounds";
        }
        return ["verified", app.version, number.textItem.contents].join("|");
    } finally {
        try {
            if (doc) doc.close(SaveOptions.DONOTSAVECHANGES);
            if (prior) app.activeDocument = prior;
        } finally { app.displayDialogs = dialogs; }
    }
})(new File(SC_PSD_INSPECT_REQUEST.path));
