// Private copies only. Retain every original layer in its original order.
(function (r) {
    var count = app.documents.length, prior = count ? app.activeDocument : null;
    var dialogs = app.displayDialogs, units = app.preferences.rulerUnits, doc, master;
    var s = stringIDToTypeID, c = charIDToTypeID;
    function openCopy(path) {
        var n = app.documents.length, opened = app.open(new File(path));
        if (app.documents.length !== n + 1) throw Error("copy");
        return opened;
    }
    function gold() {
        var color = new SolidColor(); color.rgb.hexValue = "E3BF80"; return color;
    }
    function frame(group, w, h) {
        var border = group.artLayers.add();
        border.name = "Collector | antique gold";
        var d = Math.round(h * 0.015);
        doc.selection.select([[d,d],[w-d,d],[w-d,h-d],[d,h-d]]);
        doc.selection.stroke(gold(), Math.max(2,Math.round(h/800)), StrokeLocation.INSIDE);
        doc.selection.deselect(); border.opacity = 70;
    }
    function placeBackground(group, w, h) {
        var place = new ActionDescriptor();
        place.putPath(c("null"), new File(r.plate));
        executeAction(c("Plc "), place, DialogModes.NO);
        var layer = doc.activeLayer, b = layer.bounds;
        layer.name = "Companion | generated background";
        var scale = 100 * Math.max(w/(b[2].as("px")-b[0].as("px")),h/(b[3].as("px")-b[1].as("px")));
        layer.resize(scale,scale,AnchorPosition.MIDDLECENTER);
        b = layer.bounds;
        layer.translate((w-b[0].as("px")-b[2].as("px"))/2,(h-b[1].as("px")-b[3].as("px"))/2);
        layer.move(group,ElementPlacement.INSIDE);
        return layer;
    }
    function subjectMask(layer, w, h) {
        doc.activeLayer = layer;
        var args = new ActionDescriptor();
        args.putBoolean(s("sampleAllLayers"), false);
        executeAction(s("autoCutout"),args,DialogModes.NO);
        var b = doc.selection.bounds, width = b[2].as("px")-b[0].as("px"), height = b[3].as("px")-b[1].as("px");
        if (width < w*.08 || height < h*.25 || width*height > w*h*.9) throw Error("selection");
        if (r.keep.length) doc.selection.select(r.keep,SelectionType.EXTEND,0,true);
        doc.selection.expand(Math.max(1,Math.round(h/2000)));
        doc.selection.feather(Math.max(1,Math.round(h/2000)));
        var mask = new ActionDescriptor(), ref = new ActionReference();
        mask.putClass(c("Nw  "),c("Chnl"));
        ref.putEnumerated(c("Chnl"),c("Chnl"),c("Msk "));
        mask.putReference(c("At  "),ref);
        mask.putEnumerated(c("Usng"),c("UsrM"),c("RvlS"));
        executeAction(c("Mk  "),mask,DialogModes.NO);
        layer.name = "Companion | original subject";
    }
    try {
        app.displayDialogs = DialogModes.NO; app.preferences.rulerUnits = Units.PIXELS;
        doc = openCopy(r.source);
        var w = doc.width.as("px"), h = doc.height.as("px"), layers = [], i;
        for (i=0;i<doc.layers.length;i++) layers.push(doc.layers[i]);
        var archive = doc.layerSets.add(); archive.name = "ORIGINAL REVIEW SOURCE";
        for (i=layers.length-1;i>=0;i--) layers[i].move(archive,ElementPlacement.INSIDE);
        var group = doc.layerSets.add(); group.name = "FINAL POLISHED ARTWORK";
        var plate = placeBackground(group,w,h);
        var scene = archive.artLayers.getByName(r.scene).duplicate(group,ElementPlacement.INSIDE);
        subjectMask(scene,w,h);
        for (i=archive.layers.length-1;i>=0;i--) {
            var item = archive.layers[i];
            if (!item.visible || item.name === r.scene) continue;
            var copy = item.duplicate(group,ElementPlacement.INSIDE);
            if (copy.kind === LayerKind.TEXT) copy.textItem.color = gold();
            copy.name = item.name;
        }
        archive.visible = false;
        frame(group,w,h);
        master = openCopy(r.master);
        var seal = master.artLayers.getByName("SC_EDITION_PLAQUE").duplicate(doc,ElementPlacement.PLACEATBEGINNING);
        var number = master.artLayers.getByName("SC_EDITION_NUMBER").duplicate(doc,ElementPlacement.PLACEATBEGINNING);
        master.close(SaveOptions.DONOTSAVECHANGES); master = null;
        app.activeDocument = doc;
        seal = doc.artLayers.getByName("SC_EDITION_PLAQUE");
        number = doc.artLayers.getByName("SC_EDITION_NUMBER");
        var badge = doc.layerSets.add(); badge.name = "Collector edition";
        seal.move(badge,ElementPlacement.INSIDE); number.move(badge,ElementPlacement.INSIDE);
        var factor = 100 * Math.min(w/2835,h/2004);
        badge.resize(factor,factor,AnchorPosition.TOPLEFT);
        var bb = badge.bounds;
        badge.translate(w*.075-bb[0].as("px"),h*.933-bb[3].as("px"));
        var options = new PhotoshopSaveOptions(); options.layers = true; options.embedColorProfile = true;
        doc.saveAs(new File(r.destination),options,true,Extension.LOWERCASE);
        return "saved";
    } catch (e) {
        return "failed " + e.line + " " + e.number;
    } finally {
        try {
            if (master) master.close(SaveOptions.DONOTSAVECHANGES);
            if (doc) doc.close(SaveOptions.DONOTSAVECHANGES);
            if (app.documents.length !== count) throw Error("Uncertain scene cleanup");
            if (prior) app.activeDocument = prior;
        } finally { app.displayDialogs = dialogs; app.preferences.rulerUnits = units; }
    }
})(SC_SCENE);
