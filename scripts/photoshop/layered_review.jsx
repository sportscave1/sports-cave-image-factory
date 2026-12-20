// Private PSD only. Preserve source IDs and the single original collector pair.
(function(r) {
    var n = app.documents.length, prev = n ? app.activeDocument : null, doc, merged;
    var dialogs = app.displayDialogs, units = app.preferences.rulerUnits;
    var c = charIDToTypeID, s = stringIDToTypeID, w, h, polished;
    function color(hex) { var v = new SolidColor(); v.rgb.hexValue = hex; return v; }
    function wash(name, hex, opacity, x, y, right, bottom, blur) {
        var layer = polished.artLayers.add();
        layer.name = name;
        doc.selection.select([[x,y],[right,y],[right,bottom],[x,bottom]]);
        if (blur) doc.selection.feather(Math.min(240,Math.round(blur)));
        doc.selection.fill(color(hex)); doc.selection.deselect();
        layer.opacity = opacity;
        return layer;
    }
    function place() {
        var right = r.side === 'right';
        var x = right ? w*.421 : w*.045, y = h*.084;
        var edge = right ? w*.548 : w*.452;
        wash("Portrait | ground", "0B090B", 100, right ? edge : 0, 0, right ? w : edge, h, 0);
        wash("Portrait | blend", "0B090B", 100, right ? edge-w*.024 : 0, 0,
             right ? w : edge+w*.024, h, w*.016);
        wash("Portrait | oxblood light", "69171C", 55, right ? w*.68 : w*.04, h*.27,
             right ? w*.96 : w*.32, h*.88, h*.115);
        var desc = new ActionDescriptor();
        desc.putPath(c("null"),new File(r.photo));
        executeAction(c("Plc "),desc,DialogModes.NO);
        var hero = doc.activeLayer, b = hero.bounds;
        var scale = 100*Math.min(.534*w/(b[2].as("px")-b[0].as("px")),.895*h/(b[3].as("px")-b[1].as("px")));
        hero.resize(scale,scale,AnchorPosition.MIDDLECENTER);
        b = hero.bounds;
        var width = b[2].as("px")-b[0].as("px"), height = b[3].as("px")-b[1].as("px");
        hero.translate(x+(.534*w-width)/2-b[0].as("px"), y-b[1].as("px"));
        hero.name = "Companion | replacement portrait";
        var args = new ActionDescriptor();
        args.putBoolean(s("sampleAllLayers"), false);
        executeAction(s("autoCutout"),args,DialogModes.NO);
        b = doc.selection.bounds;
        if (b[2].as("px")-b[0].as("px") < width*.24 ||
            b[3].as("px")-b[1].as("px") < height*.5) throw Error("subject mask");
        doc.selection.contract(Math.max(1,Math.round(h/1100)));
        doc.selection.feather(Math.max(1,Math.round(h/1500)));
        var mask = new ActionDescriptor(), ref = new ActionReference();
        mask.putClass(c("Nw  "),c("Chnl"));
        ref.putEnumerated(c("Chnl"),c("Chnl"),c("Msk "));
        mask.putReference(c("At  "),ref);
        mask.putEnumerated(c("Usng"),c("UsrM"),c("RvlS"));
        executeAction(c("Mk  "),mask,DialogModes.NO);
        doc.activeChannels = doc.componentChannels;
        var cutoff = y+height;
        wash("Portrait | shadow", "0B090B", 100, right ? w*.59 : 0, cutoff-h*.109,
             right ? w : w*.41, h, h*.062);
        wash("Portrait | falloff", "0B090B", 100, right ? w*.545 : 0, cutoff-h*.045,
             right ? w : w*.455, h, h*.021);
        var rule = polished.artLayers.add(); rule.name = "Collector | gold keyline";
        var d = Math.round(w*.0215);
        doc.selection.select([[d,d],[w-d,d],[w-d,h-d],[d,h-d]]);
        doc.selection.stroke(color("CDA961"),Math.max(2,Math.round(h/800)),StrokeLocation.INSIDE);
        doc.selection.deselect(); rule.opacity = 80;
        d += Math.round(w*.006);
        doc.selection.select([[d,d],[w-d,d],[w-d,h-d],[d,h-d]]);
        doc.selection.stroke(color("6B5131"),1,StrokeLocation.INSIDE);
        doc.selection.deselect();
    }
    try {
        app.displayDialogs = DialogModes.NO; app.preferences.rulerUnits = Units.PIXELS;
        var opened = app.open(new File(r.source));
        if (app.documents.length !== n+1) throw Error("open");
        doc = opened; w = doc.width.as("px"); h = doc.height.as("px");
        var plaque = doc.artLayers.getByName("SC_EDITION_PLAQUE");
        var number = doc.artLayers.getByName("SC_EDITION_NUMBER");
        var layers = [], i;
        for (i=0;i<doc.layers.length;i++) {
            var item = doc.layers[i];
            if (item.id !== plaque.id && item.id !== number.id) layers.push(item);
        }
        plaque.visible = false; number.visible = false;
        merged = doc.duplicate("Companion review snapshot",true);
        var snapshot = merged.activeLayer.duplicate(doc, ElementPlacement.PLACEATBEGINNING);
        merged.close(SaveOptions.DONOTSAVECHANGES); merged = null;
        app.activeDocument = doc;
        snapshot.name = "ORIGINAL EDITABLE ARTWORK"; snapshot.visible = false;
        var archive = doc.layerSets.add(); archive.name = "ORIGINAL REVIEW SOURCE";
        for (i=layers.length-1;i>=0;i--) {
            var moving = layers[i];
            if (moving.isBackgroundLayer) moving.isBackgroundLayer = false;
            var locked = moving.allLocked;
            if (locked) moving.allLocked = false;
            if (archive.layers.length) moving.move(archive.layers[0],ElementPlacement.PLACEBEFORE);
            else moving.move(archive,ElementPlacement.INSIDE);
            if (locked) moving.allLocked = true;
        }
        archive.visible = false;
        polished = doc.layerSets.add(); polished.name = "FINAL POLISHED ARTWORK";
        var base = snapshot.duplicate(polished,ElementPlacement.INSIDE);
        base.name = "Companion | source composite"; base.visible = true;
        doc.activeLayer = base;
        var grade = wash("Companion | contrast","110E17",35,0,0,w,h,0);
        grade.blendMode = BlendMode.SOFTLIGHT;
        if (r.photo) place();
        plaque.visible = true; number.visible = true;
        plaque.move(doc,ElementPlacement.PLACEATBEGINNING);
        number.move(doc,ElementPlacement.PLACEATBEGINNING);
        var opt = new PhotoshopSaveOptions(); opt.layers = true; opt.embedColorProfile = true;
        doc.saveAs(new File(r.destination),opt,true,Extension.LOWERCASE);
        return "saved";
    } catch(e) {return "failed "+e.line+" "+e.number;}
    finally {
        try {
            if (merged) merged.close(SaveOptions.DONOTSAVECHANGES);
            if (doc) doc.close(SaveOptions.DONOTSAVECHANGES);
            if (app.documents.length !== n) throw Error("Review cleanup uncertain");
            if (prev) app.activeDocument = prev;
        } finally {app.displayDialogs = dialogs; app.preferences.rulerUnits = units;}
    }
})(SC_LAYERED);
