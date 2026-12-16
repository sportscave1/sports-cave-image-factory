// The native host supplies only its own private paths and approved plain text.
(function (request) {
    var count = app.documents.length, prior = count ? app.activeDocument : null;
    var dialogs = app.displayDialogs, doc = null, units = app.preferences.rulerUnits;
    function rgb(hex) {
        var c = new SolidColor(); c.rgb.hexValue = hex; return c;
    }
    function panel(name, x, y, w, h, color) {
        var layer = doc.artLayers.add(); layer.name = name;
        doc.selection.select([[x,y],[x+w,y],[x+w,y+h],[x,y+h]]);
        doc.selection.fill(rgb(color)); doc.selection.deselect();
    }
    function title(value, x, y, size, width, color, face) {
        var layer = doc.artLayers.add(); layer.kind = LayerKind.TEXT;
        var t = layer.textItem;
        t.contents = value; t.font = face; t.color = rgb(color);
        t.size = UnitValue(size, "px"); t.position = [UnitValue(x,"px"),UnitValue(y,"px")];
        var span = layer.bounds[2].as("px") - layer.bounds[0].as("px");
        if (span > width) t.size = UnitValue(Math.floor(size * width / span),"px");
        if (t.size.as("px") < 24 || layer.bounds[2].as("px") > x + width + 20) throw Error("title fit");
    }
    try {
        app.displayDialogs = DialogModes.NO; app.preferences.rulerUnits = Units.PIXELS;
        var opened = app.open(new File(request.master));
        if (app.documents.length !== count + 1) throw Error("copy open");
        doc = opened;
        var seal = doc.artLayers.getByName("SC_EDITION_PLAQUE");
        var number = doc.artLayers.getByName("SC_EDITION_NUMBER");
        if (request.edit) {
            // Archive the complete scene once, keeping a single collector pair.
            var layers = [], i;
            for (i = 0; i < doc.layers.length; ++i) {
                var current = doc.layers[i];
                if (current.id !== seal.id && current.id !== number.id) layers.push(current);
            }
            var finalGroup = doc.layerSets.add();
            finalGroup.name = "FINAL POLISHED ARTWORK";
            for (i = layers.length - 1; i >= 0; --i) layers[i].move(finalGroup, ElementPlacement.INSIDE);
            var archive = finalGroup.duplicate();
            archive.name = "ORIGINAL REVIEW SOURCE";
            archive.visible = false;
            var editable = request.photo ?
                finalGroup.artLayers.getByName("Verified original").duplicate(doc, ElementPlacement.PLACEATBEGINNING) :
                archive.duplicate();
            editable.name = "ORIGINAL EDITABLE ARTWORK";
            editable.visible = false;
            function findGround(group) {
                for (var j=0; j<group.layers.length; j++) {
                    var layer = group.layers[j];
                    if (!layer.visible) continue;
                    if (layer.typename === "LayerSet") {
                        var found = findGround(layer);
                        if (found) return found;
                    } else if (layer.name === "Background | charcoal") return layer;
                }
                return null;
            }
            var ground = findGround(finalGroup);
            if (!ground) throw Error("background");
            doc.activeLayer = ground;
            doc.selection.selectAll();
            doc.selection.fill(rgb(request.alternate ? "101619" : "102033"));
            doc.selection.deselect();
        } else {
            for (var i = 0; i < doc.layers.length; i++) {
                var item = doc.layers[i];
                if (item.id !== seal.id && item.id !== number.id) item.visible = false;
            }
            doc.activeLayer = seal;
            panel("Background | charcoal",0,0,2835,2004,request.photo ? "101619" : "102033");
            if (!request.photo) {
                // Dark collector print with a gold track motif and editable title lines.

                for (var k=0; k<9; ++k) {
                    var track = doc.artLayers.add();
                    track.name = "Background | track " + (k+1);
                    var x = 1800 + 132*k;
                    doc.selection.select([[x,0],[x+92,0],[x-800,2004],[x-892,2004]]);
                    doc.selection.fill(rgb(k===6 ? "304353" : "192E42"));
                    doc.selection.deselect();
                }
                panel("Typography | upper rule",212,265,2411,5,"C59F62");
                panel("Typography | accent",212,266,390,19,"C59F62");
                panel("Typography | lower rule",212,1540,2411,4,"C59F62");
                var words = request.title.split(/\s+/), lines = [], line = "";
                var limit = Math.max(15, Math.ceil(request.title.length / 3));
                for (var j=0; j<words.length; ++j) {
                    if (!words[j]) continue;
                    if (line && line.length + words[j].length + 1 > limit && lines.length < 3) {
                        lines.push(line); line = "";
                    }
                    line += (line ? " " : "") + words[j];
                }
                if (line) lines.push(line);
                var step = Math.min(415, Math.floor(1110/lines.length));
                for (var j=0; j<lines.length; ++j)
                    title(lines[j],202,Math.round(910+step*(j-(lines.length-1)/2+0.29)),
                          Math.floor(step*0.98),2400,j===lines.length-1?"E4BD7C":"F3F0E7","Arial-BoldMT");
            } else {
                panel("Background | gallery mount",924,0,1911,2004,"1E272B");
                panel("Background | gold keyline",1000,376,1746,1252,"AD8852");
                panel("Background | inner keyline",1003,379,1740,1246,"101619");
                panel("Typography | rule",126,680,156,6,"C39B60");
                title(request.title,126,840,70,740,"DBB87E","ArialMT");
                var words = request.subject.toUpperCase().split(/\s+/);
                var first = words.length > 1 ? words.slice(0,-1).join(" ") : "";
                if (first) title(first,120,1040,132,754,"EFEADE","Arial-BoldMT");
                title(words[words.length-1],120,1210,158,754,"EFEADE","Arial-BoldMT");
                var place = new ActionDescriptor();
                place.putPath(charIDToTypeID("null"),new File(request.photo));
                executeAction(charIDToTypeID("Plc "),place,DialogModes.NO);
                var photo = doc.activeLayer;
                if (photo.kind !== LayerKind.SMARTOBJECT) throw Error("photo placement");
                var b = photo.bounds;
                var scale = 100 * Math.min(1710/(b[2].as("px")-b[0].as("px")),1216/(b[3].as("px")-b[1].as("px")));
                photo.resize(scale,scale,AnchorPosition.MIDDLECENTER);
                b = photo.bounds;
                photo.translate(1873-(b[0].as("px")+b[2].as("px"))/2,1002-(b[1].as("px")+b[3].as("px"))/2);
                photo.name = "Verified original"; photo.allLocked = true;
            }
        }
        seal.move(doc, ElementPlacement.PLACEATBEGINNING);
        number.move(doc, ElementPlacement.PLACEATBEGINNING);
        var options = new PhotoshopSaveOptions();
        options.layers = true; options.embedColorProfile = true;
        doc.saveAs(new File(request.destination),options,true,Extension.LOWERCASE);
        return "saved";
    } catch (error) {
        return "failed " + error.line + " " + error.number;
    } finally {
        try {
            if (doc) doc.close(SaveOptions.DONOTSAVECHANGES);
            if (app.documents.length !== count) throw Error("Uncertain fallback cleanup");
            if (prior) app.activeDocument = prior;
        } finally { app.preferences.rulerUnits = units; app.displayDialogs = dialogs; }
    }
})(SC_BLOCKED_DESIGN);
