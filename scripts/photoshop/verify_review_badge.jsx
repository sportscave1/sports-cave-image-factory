// Only the host's temporary copy is opened. Existing documents stay untouched.
(function (file) {
    var prior = app.documents.length ? app.activeDocument : null;
    var count = app.documents.length, doc = null, dialogs = app.displayDialogs;
    try {
        app.displayDialogs = DialogModes.NO;
        var opened;
        try {
            opened = app.open(file);
        } catch (openError) {
            if (openError.number === 8000 && app.documents.length === count)
                return "open failed 8000";
            throw openError;
        }
        if (app.documents.length !== count + 1) throw new Error("unexpected document");
        doc = opened;
        // Include nested layers and refuse ambiguous or hidden source copies.
        var numbers = [], plaques = [];
        function visit(parent, visible) {
            var layers = parent.layers;
            for (var j = 0; j < layers.length; j++) {
                var layer = layers[j], shown = visible && layer.visible;
                if (layer.typename === "LayerSet") visit(layer, shown);
                else if (layer.name === "SC_EDITION_NUMBER") numbers.push(shown ? layer : null);
                else if (layer.name === "SC_EDITION_PLAQUE") plaques.push(shown ? layer : null);
            }
        }
        visit(doc, true);
        if (numbers.length !== 1 || plaques.length !== 1) return "missing or duplicate badge";
        var number = numbers[0], plaque = plaques[0];
        if (!number || !plaque) return "hidden badge";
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
    } catch (error) {
        // A handled inspection failure is a completed call only after cleanup.
        if (!doc && app.documents.length !== count) throw error;
        return "inspection failed at line " + error.line + " code " + error.number;
    } finally {
        try {
            if (doc) doc.close(SaveOptions.DONOTSAVECHANGES);
            if (app.documents.length !== count) throw new Error("Review cleanup uncertain");
            if (prior) app.activeDocument = prior;
        } finally { app.displayDialogs = dialogs; }
    }
})(new File(SC_PSD_INSPECT_REQUEST.path));
