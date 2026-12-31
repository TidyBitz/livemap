/*
 * Upcoming rocket launches from The Space Devs' Launch Library 2: a marker on the pad with a countdown,
 * for launches inside the chosen window. No flight paths: nobody publishes those as data.
 */
import QtQuick
import QtQuick.Window
import QtQuick.Shapes
import "geo.js" as Geo

Item {
    id: overlay
    property var cfg: null
    property string helper: ""
    property bool slow: false

    readonly property real unit: Math.max(1, Screen.width / 1920)   // screen pixels: a zoomed-in frame keeps marks the same size
    readonly property real staleHours: cfg ? cfg.StaleHours : 6
    readonly property color ink: cfg ? cfg.LaunchColor : "#ffffff"
    readonly property real windowHours: [24, 48, 72, 168][cfg ? cfg.LaunchWindow : 2] || 72
    readonly property int labelMode: cfg ? cfg.LaunchLabels : 2          // 0 none, 1 countdown, 2 rocket, mission and countdown
    readonly property int labelPx: Math.round((cfg ? cfg.LaunchLabelSize : 10) * unit)
    readonly property bool twoLines: cfg ? cfg.LaunchLabelTwoLines : true
    readonly property bool labelPlate: cfg ? cfg.LaunchLabelPlate : true
    readonly property color labelColor: cfg && !cfg.LaunchTextFollows ? cfg.LaunchTextColor : ink
    readonly property bool pulseSoon: cfg ? cfg.LaunchPulse : true
    readonly property int pulseMs: cfg ? cfg.PulseDuration : 2800
    readonly property int periodMs: (cfg ? cfg.PulsePeriod : 5) * 1000
    readonly property real markScale: (cfg ? cfg.MarkerScale : 100) / 100
    readonly property real mark: 6 * unit * markScale
    readonly property bool pictures: cfg ? cfg.LaunchMarkerStyle === 1 : false
    readonly property real pictureSize: (cfg ? cfg.LaunchPictureSize : 18) * unit * markScale
    property var launches: []
    property string note: ""
    readonly property string hint: note
    // ---- hazard zones: the Coast Guard's boxes for launches, booster landings and capsule reentries, drawn only in
    // the hour around a window (dashed before, solid while the hazard is live), so a busy launch week stays quiet
    readonly property bool zonesOn: cfg ? cfg.LaunchZones : false
    readonly property color zoneInk: cfg ? cfg.LaunchZoneColor : "#ffb347"
    readonly property real zoneAlpha: (cfg ? cfg.LaunchZoneOpacity : 100) / 100   // the boxes' lines and fill
    readonly property int zoneLabels: cfg ? cfg.LaunchZoneLabels : 1   // 0 none, 1 short, 2 full
    readonly property int zoneLabelPx: Math.round((cfg ? cfg.LaunchZoneLabelSize : 7) * unit)
    readonly property bool zoneLabelPlate: cfg ? cfg.LaunchZoneLabelPlate : true
    readonly property color zoneLabelColor: cfg && !cfg.LaunchZoneTextFollows ? cfg.LaunchZoneTextColor : zoneInk
    property var zones: []
    property string zonesNote: ""
    readonly property real zoneLead: 3600                              // seconds before a window a box appears
    function zoneWindow(area, zone) {                                  // the window nearest to now: [start, end] or null
        var best = null;
        for (var i = 0; i < area.windows.length; i++) {
            var w = area.windows[i];
            if (w[1] < now - 1800) continue;                           // over, half an hour ago
            if (zone && zone.flown_at && w[0] > zone.flown_at + 3600) continue;   // a backup day's window for a rocket that has flown
            if (zone && zone.net && w[1] < zone.net - 12 * 3600) continue;      // a primary or backup day the launch has already slipped past
            if (zone && zone.orphan && i > 0 && w[0] > area.windows[0][1]) continue;   // a notice no launch claims: its first window only, never the backup days
            if (!best || w[0] < best[0]) best = w;
        }
        return best;
    }
    readonly property var shownZones: !zonesOn ? [] : (function () {
        var out = [];
        zones.forEach(function (z) {
            z.areas.forEach(function (a) {
                var w = zoneWindow(a, z);
                if (!w || w[0] - now > zoneLead) return;
                var live = now >= w[0] && now <= w[1];
                var who = (z.sources || []).map(function (s) { return { uscg: "Coast Guard", faa: "FAA", nga: "NGA" }[s.source] || s.source; }).join(" + ");
                var slipped = !!z.slipped;                             // the helper checked the mission against the launch list
                var areaWord = a.name !== "" ? a.name.toLowerCase() : z.kind === "reentry" ? "space debris area" : "launch hazard area " + a.label;
                var full = z.mission + " \u00b7 " + areaWord
                           + " \u00b7 " + (live ? "hazard live until " + Geo.clockText(w[1]) : "window in " + Geo.spanText((w[0] - now) / 3600)) + (who !== "" ? " \u00b7 " + who : "")
                           + (slipped ? " \u00b7 notice for a slipped launch" : "");
                var brief = z.mission.replace(/^SPACEX /i, "") + (a.name !== "" ? "" : z.kind === "reentry" ? " \u00b7 space debris" : " \u00b7 " + a.label)
                            + " \u00b7 " + (live ? "until " + Geo.clockText(w[1]) : "in " + Geo.spanText((w[0] - now) / 3600));
                out.push({ key: z.id + a.label, zone: z, area: a, window: w, live: live, who: who, slipped: slipped,
                           text: overlay.zoneLabels === 2 ? full : brief });
            });
        });
        return out;
    })()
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
    property int fps: 30
    property real clock: 0
    property real now: Date.now() / 1000
    // the clock ticks every 30 s normally, every second in the last ten minutes before a lift-off
    readonly property bool finalApproach: shown.some(function (L) { return L.net - now < 600 && L.net - now > -120; })
    Timer { interval: overlay.finalApproach ? 1000 : 30000; running: overlay.shown.length > 0; repeat: true; onTriggered: overlay.now = Date.now() / 1000 }
    // the pulse clock is shared: main.qml advances one clock for every layer, so all pulses move in the same frame
    readonly property bool pulseWanted: pulseSoon && shown.some(soon)
    function soon(L) { return L.net - now < 3600 && L.net - now > -1800 }
    // one marker per pad: the earliest launch there; keep a launch for half an hour after lift-off
    // Pads are grouped by site (the Cape's and Vandenberg's several pads are a few km apart and would print over
    // each other); the earliest launch is the marker and its label says how many more are queued there.
    readonly property var shown: (function () {
        var bySite = {}, out = [];
        launches.filter(function (L) { return (L.net - now > -1800 || (L.past && L.net - now > -12 * 3600)) && L.net - now < windowHours * 3600; })
            .sort(function (a, b) { return a.net - b.net; })
            .forEach(function (L) {
                var k = (L.site || "") !== "" ? L.site : L.lat.toFixed(1) + "/" + L.lon.toFixed(1);
                if (!bySite[k]) { bySite[k] = L; L.more = 0; out.push(L); } else bySite[k].more++;
            });
        return out;
    })()
    function px(lon) { return (lon + 180) / 360 * width }
    function py(lat) { return (90 - lat) / 180 * height }
    function countdown(L) {
        var s = L.net - now;
        if (s < 0) return s > -120 ? "LIFT-OFF" : "lift-off " + Geo.spanText(-s / 3600) + " ago";
        var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = Math.floor(s % 60);
        if (s < 600) return "T−" + m + ":" + (sec < 10 ? "0" : "") + sec;                      // final approach: mm:ss
        return "T−" + (h >= 48 ? Math.round(h / 24) + " d" : h > 0 ? h + " h " + (m < 10 ? "0" : "") + m + " min" : m + " min");
    }
    function imminent(L) { return L.net - now < 600 && L.net - now > -120 }
    function describe(L) {
        // rocket and countdown on the first line; the mission (often a long payload name) on a line of its own
        var text = countdown(L) + (L.status !== "Go" && L.status !== "" ? " (" + L.status + ")" : "") + (L.more > 0 ? " · +" + L.more + " more here" : "");
        return labelMode === 2 ? L.rocket + " · " + text + (L.mission !== "" ? (twoLines ? "\n" : " · ") + L.mission : "") : text;
    }
    readonly property var labelSpecs: (labelMode === 0 ? [] : shown.map(function (L) {
        return { x: px(L.lon), y: py(L.lat), gap: mark + 4 * unit, side: "right",
                 text: describe(L), px: imminent(L) ? Math.round(labelPx * 1.25) : labelPx, color: imminent(L) ? Qt.color("#ffd166") : labelColor, plate: labelPlate, bold: soon(L), alpha: 1 };
    }))
    // the zones' labels, a list of their own: LabelPass styles them with the Zone label settings (size, colour, plate, style row)
    readonly property var zoneSpecs: zoneLabels === 0 ? [] : shownZones.map(function (Z) {
        var c = ringCentre(Z.area.ring);
        return { x: px(c.lon), y: py(c.lat), gap: 2 * unit, side: "right", text: Z.text, px: zoneLabelPx, color: zoneLabelColor, plate: zoneLabelPlate, bold: Z.live && !Z.slipped, alpha: Z.slipped ? 0.5 : Z.live ? 1 : 0.8 };
    })

    Exec {
        id: exec
        onNewData: (source, data) => {
            disconnectSource(source);
            try {
                var r = JSON.parse(data.stdout);
                if (r.note && !(r.launches && r.launches.length) && overlay.launches.length > 0) { console.warn("livemap launches: keeping the previous data -", r.note); overlay.note = r.note; return; }
                overlay.launches = r.launches || [];
                overlay.note = r.note || "";
                overlay.now = Date.now() / 1000;
                console.warn("livemap launches:", overlay.launches.length, "upcoming,", overlay.shown.length, "inside the window", overlay.note);
            } catch (e) { overlay.note = "Launches: the helper did not answer properly"; }
        }
    }
    Timer {                                       // the helper caches the list for an hour (Launch Library allows 15 requests an hour)
        interval: (overlay.slow ? 180 : 60) * 60000
        running: overlay.helper !== ""
        repeat: true
        triggeredOnStart: true
        onTriggered: {
            exec.connectSource("python3 '" + overlay.helper + "' launches --stale " + overlay.staleHours + " # " + Date.now());
            if (overlay.zonesOn) zoneExec.connectSource("python3 '" + overlay.helper + "' hazards # " + Date.now());
        }
    }
    onZonesOnChanged: if (zonesOn && helper !== "") zoneExec.connectSource("python3 '" + helper + "' hazards # " + Date.now())
    Exec {
        id: zoneExec
        onNewData: (source, data) => {
            disconnectSource(source);
            try {
                var r = JSON.parse(data.stdout);
                overlay.zones = r.zones || [];
                overlay.zonesNote = r.note || (r.problems && r.problems.length ? r.problems[0] : "");
                console.warn("livemap launch zones:", overlay.zones.length, "notices,", overlay.shownZones.length, "drawn", overlay.zonesNote);
            } catch (e) { overlay.zonesNote = "Hazard zones: the helper did not answer properly"; }
        }
    }

    Repeater {                                    // the hazard boxes, under the pad markers
        model: overlay.shownZones
        Shape {
            required property var modelData
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                // a slipped launch's notice stays dashed and faint even inside its window: the box is on the books, the rocket is not
                strokeColor: Qt.rgba(overlay.zoneInk.r, overlay.zoneInk.g, overlay.zoneInk.b, overlay.zoneAlpha * (modelData.slipped ? 0.35 : modelData.live ? 0.9 : 0.6))
                strokeWidth: (modelData.live && !modelData.slipped ? 1.6 : 1) * overlay.unit
                strokeStyle: modelData.live && !modelData.slipped ? ShapePath.SolidLine : ShapePath.DashLine
                dashPattern: [4, 3]
                fillColor: Qt.rgba(overlay.zoneInk.r, overlay.zoneInk.g, overlay.zoneInk.b, overlay.zoneAlpha * (modelData.slipped ? 0.03 : modelData.live ? 0.16 : 0.06))
                joinStyle: ShapePath.RoundJoin
                PathMultiline { paths: overlay.ringPath(modelData.area.ring) }
            }
        }
    }

    Repeater {
        model: overlay.shown
        Item {
            id: pad
            required property var modelData
            required property int index
            x: overlay.px(modelData.lon)
            y: overlay.py(modelData.lat)
            Rectangle {                               // ripple in the last hour before lift-off
                readonly property real s: overlay.pulseSoon && overlay.soon(pad.modelData) && overlay.fps > 0 ? Geo.pulse(overlay.clock, 500 + pad.index, overlay.pulseMs, overlay.periodMs) : -1   // reads the clock only while pulsing: an idle ring costs nothing per tick
                visible: overlay.pulseSoon && overlay.soon(pad.modelData) && overlay.fps > 0 && s >= 0
                anchors.centerIn: parent
                readonly property real boost: overlay.imminent(pad.modelData) ? 1.6 : 1
                width: overlay.mark * (2 + 4 * Math.max(0, s)) * boost; height: width; radius: width / 2
                color: "transparent"
                border.color: overlay.imminent(pad.modelData) ? Qt.rgba(1, 0.82, 0.4, (1 - Math.max(0, s)) * 0.95) : Qt.rgba(overlay.ink.r, overlay.ink.g, overlay.ink.b, (1 - Math.max(0, s)) * 0.85)
                border.width: 1.5 * overlay.unit * boost
            }
            readonly property real grow: overlay.imminent(modelData) ? 1.5 : 1   // the marker grows in the last ten minutes
            LaunchGlyph {                             // a rocket, standing on the pad
                visible: !overlay.pictures
                x: -width / 2; y: -height * 0.85
                size: overlay.mark * 2.4 * pad.grow
                color: overlay.ink
            }
            Image {                                   // or a picture: the rocket on its pad, lifting off once T-0 has passed
                visible: overlay.pictures
                source: overlay.pictures ? Qt.resolvedUrl("../images/" + (pad.modelData.net <= overlay.now ? "liftoff.png" : "pad.png")) : ""
                x: -width / 2; y: -height * 0.9
                width: overlay.pictureSize * 0.8 * pad.grow; height: overlay.pictureSize * pad.grow
                fillMode: Image.PreserveAspectFit
                sourceSize.height: 256
                smooth: true; mipmap: true
                asynchronous: true
            }
            Rectangle { anchors.centerIn: parent; width: 3 * overlay.unit; height: width; radius: width / 2; color: overlay.ink }
        }
    }
}
