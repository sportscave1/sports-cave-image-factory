// Read only a private, uniquely named copy. Never close another document.
(function (file) {
    var previous = app.documents.length ? app.activeDocument : null;
    var count = app.documents.length, doc = null, dialogs = app.displayDialogs;
    try {
        for (var i = 0; i < count; ++i) {
            try { if (app.documents[i].fullName.fsName == file.fsName) return "already open"; } catch (_) {}
        }
        app.displayDialogs = DialogModes.NO;
        var opened = app.open(file);
        if (app.documents.length !== count + 1) return "not a new document";
        doc = opened;
        var n = doc.artLayers.getByName("SC_EDITION_NUMBER");
        var p = doc.artLayers.getByName("SC_EDITION_PLAQUE");
        var a = doc.artLayers.getByName("Verified original");
        var b = doc.artLayers.getByName("Background");
        var ref = new ActionReference();
        ref.putIdentifier(charIDToTypeID("Lyr "), a.id);
        var hasMask = executeActionGet(ref).getBoolean(stringIDToTypeID("hasUserMask"));
        if (!a.visible || !a.allLocked || !hasMask || !b.visible || !p.visible ||
            p.kind !== LayerKind.SMARTOBJECT || !n.visible || n.kind !== LayerKind.TEXT ||
            n.textItem.contents !== "001 / 100" || doc.layers.length !== 8 ||
            doc.width.as("px") !== 2835 || doc.height.as("px") !== 2004 ||
            doc.mode !== DocumentMode.RGB || doc.bitsPerChannel !== BitsPerChannelType.EIGHT ||
            doc.colorProfileName.indexOf("sRGB") < 0) return "invalid native layers";
        return ["verified",app.version,doc.resolution,doc.colorProfileName,n.textItem.contents].join("|");
    } finally {
        try {
            if (doc) doc.close(SaveOptions.DONOTSAVECHANGES);
            if (previous) app.activeDocument = previous;
        } finally { app.displayDialogs = dialogs; }
    }
})(new File(SC_PSD_INSPECT_REQUEST.path));
