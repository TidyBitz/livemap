// Flight restrictions: the FAA's temporary flight restrictions (security, VIP, hazards, air shows, drone bans,
// special) as boxes over the map, from the same list the launch hazard zones read. A box is drawn from an hour
// before its window (dashed) to its close (solid), as the launch zones are. US airspace only; the helper caches the
// list an hour and keeps the last good one through an outage.
import QtQuick
import QtQuick.Window
import QtQuick.Shapes
import "geo.js" as Geo

Item {
    id: overlay
    property var cfg: null
    property string helper: ""
    property bool slow: false
    property int fps: 30
    property real clock: 0
    readonly property real unit: Math.max(1, Screen.width / 1920)
    readonly property color ink: cfg ? cfg.TfrColor : "#c77dff"
    readonly property real alpha: (cfg ? cfg.TfrOpacity : 100) / 100
    readonly property int labelMode: cfg ? cfg.TfrLabels : 1              // 0 none, 1 short (kind, place, until), 2 full (with the NOTAM and the altitude)
    readonly property int labelPx: Math.round((cfg ? cfg.TfrLabelSize : 7) * unit)
    readonly property bool labelPlate: cfg ? cfg.TfrLabelPlate : true
    readonly property color labelColor: cfg && !cfg.TfrTextFollows ? cfg.TfrTextColor : ink
    readonly property string types: cfg ? cfg.TfrTypes : "security,vip,hazard,airshow,drone,special"   // the kinds shown
    readonly property int standing: cfg ? cfg.TfrStanding : 0            // 0 all, 1 not the standing ones (over 30 days), 2 only issued this week
    property string focusKey: ""                                          // the widget's hovered event: its boxes are drawn even before their hour
    readonly property real lead: 3600                                     // a box appears an hour before its window
    readonly property string hint: note
    property string note: ""
    property var zones: []
    property real now: Date.now() / 1000
    Timer { interval: 60000; running: overlay.zones.length > 0; repeat: true; onTriggered: overlay.now = Date.now() / 1000 }

    function px(lon) { return (lon + 180) / 360 * width }
    function py(lat) { return (90 - lat) / 180 * height }
    function ringPath(ring) {
        var pts = [];
        for (var i = 0; i < ring.length; i++) pts.push(Qt.point(px(ring[i][1]), py(ring[i][0])));
        if (pts.length) pts.push(pts[0]);
        return [pts];
    }
    function ringCentre(ring) {
        var la = 0, lo = 0;
        for (var i = 0; i < ring.length; i++) { la += ring[i][0]; lo += ring[i][1]; }
        return { lat: la / ring.length, lon: lo / ring.length };
    }
    // the FAA's type names, to the setting's words
    function typeKey(z) {
        var t = (z.raw_type || "").toUpperCase();
        return t === "SECURITY" ? "security" : t === "VIP" ? "vip" : t === "HAZARDS" ? "hazard" : t.indexOf("AIR SHOW") === 0 ? "airshow" : t.indexOf("UAS") === 0 ? "drone" : t.indexOf("SPACE") === 0 ? "space" : "special";
    }
    function zoneWindow(area) {                                           // the window nearest to now: [start, end] or null
        var best = null;
        for (var i = 0; i < area.windows.length; i++) {
            var w = area.windows[i];
            if (w[1] < now - 1800) continue;
            if (!best || w[0] < best[0]) best = w;
        }
        return best;
    }
    // what is drawn: each area whose window is live or within the lead, of a kind that is on
    readonly property var shown: {
        var out = [], on = types.split(",");
        for (var i = 0; i < zones.length; i++) {
            var z = zones[i];
            var focused = focusKey !== "" && focusKey === "tfr:" + z.notam;
            if (!focused) {
                if (on.indexOf(typeKey(z)) < 0) continue;
                if (standing === 1 && (z.last - z.first) > 30 * 86400) continue;
                if (standing === 2 && (z.issued || 0) < now - 7 * 86400) continue;
            }
            for (var j = 0; j < (z.areas || []).length; j++) {
                var a = z.areas[j], w = zoneWindow(a);
                if (!w || (w[0] - now > lead && !focused)) continue;
                var live = w[0] <= now && now <= w[1];
                var brief = z.type + " \u00b7 " + (z.region || z.name) + " \u00b7 " + (live ? "until " + Geo.clockText(w[1]) : "in " + Geo.spanText((w[0] - now) / 3600));
                var full = z.type + " \u00b7 " + z.name + (a.altitude ? " \u00b7 " + a.altitude : "") + " \u00b7 " + (live ? "in force until " + Geo.clockText(w[1]) : "from " + Geo.clockText(w[0])) + " \u00b7 FDC " + z.notam;
                out.push({ key: z.id + a.label, zone: z, area: a, window: w, live: live, text: labelMode === 2 ? full : brief });
            }
        }
        return out;
    }
    readonly property var labelSpecs: labelMode === 0 ? [] : shown.map(function (Z) {
        var c = ringCentre(Z.area.ring);
        return { x: px(c.lon), y: py(c.lat), gap: 2 * unit, side: "right", text: Z.text, px: labelPx, color: labelColor, plate: labelPlate, bold: Z.live, alpha: Z.live ? 1 : 0.8 };
    })

    function ask() { if (helper !== "") exec.connectSource("python3 '" + helper + "' tfrs # " + Date.now()) }
    onHelperChanged: ask()
    Timer { interval: 1800000; running: overlay.helper !== ""; repeat: true; onTriggered: overlay.ask() }
    Exec {
        id: exec
        onNewData: (source, data) => {
            disconnectSource(source);
            try {
                var r = JSON.parse(data.stdout);
                if (r.error) throw new Error(r.error);
                overlay.zones = r.zones || [];
                overlay.note = r.problems && r.problems.length ? "flight restrictions: " + r.problems[0] : "";
                console.warn("livemap flight restrictions:", overlay.zones.length, "listed,", overlay.shown.length, "drawn", overlay.note);
            } catch (e) { overlay.note = "flight restrictions: the helper did not answer properly"; }
        }
    }

    Repeater {
        model: overlay.shown
        Shape {
            required property var modelData
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Qt.rgba(overlay.ink.r, overlay.ink.g, overlay.ink.b, overlay.alpha * (modelData.live ? 0.9 : 0.6))
                strokeWidth: (modelData.live ? 1.4 : 1) * overlay.unit
                strokeStyle: modelData.live ? ShapePath.SolidLine : ShapePath.DashLine
                dashPattern: [4, 3]
                fillColor: Qt.rgba(overlay.ink.r, overlay.ink.g, overlay.ink.b, overlay.alpha * (modelData.live ? 0.14 : 0.05))
                joinStyle: ShapePath.RoundJoin
                PathMultiline { paths: overlay.ringPath(modelData.area.ring) }
            }
        }
    }
}
