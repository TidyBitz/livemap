// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 tidybitz
/*
 * Live World Map Events: a panel or desktop widget that lists the newest events the wallpaper tracks
 * (earthquakes, storms, floods, volcanoes, wildfires, launches, satellites), each opening its source in the
 * browser, plus quick controls for the map. It reuses the wallpaper's helper script and caches: nothing
 * is fetched twice. The controls write mode.json in the data folder; the wallpaper reads it within 20 s.
 */
import QtQuick
import QtCore
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PC3
import org.kde.plasma.extras as PlasmaExtras
import org.kde.ksvg as KSvg
import org.kde.kirigami as Kirigami

PlasmoidItem {
    id: root

    // The wallpaper's helper, wherever kpackagetool put the wallpaper: the user's data dir first, then the
    // system one. The executable engine runs through a shell, so the lookup is a shell one-liner.
    // Text size: one setting scales the rows, the bubble and the Sky tab (the charts the helper draws are always
    // at their large step: they are pictures, scaled by the bubble). The theme's size is the middle step, so a
    // widget that was fine stays fine.
    readonly property int textStep: { var v = Number(Plasmoid.configuration.TextSize); return isNaN(v) ? 1 : Math.max(0, Math.min(3, Math.round(v))); }
    readonly property real textScale: [0.88, 1, 1.18, 1.36][textStep]
    onTextStepChanged: console.info("livemap widget: text size step", textStep, "scale", textScale, "- base", Kirigami.Theme.defaultFont.pointSize, "pt, small", Kirigami.Theme.smallFont.pointSize, "pt")
    readonly property real pt: Kirigami.Theme.defaultFont.pointSize * textScale
    readonly property real smallPt: Kirigami.Theme.smallFont.pointSize * textScale
    readonly property string helperShell: 'f="${XDG_DATA_HOME:-$HOME/.local/share}/plasma/wallpapers/io.github.tidybitz.livemap.wallpaper/contents/helper/livemap-helper.py"; '
        + '[ -f "$f" ] || f=/usr/share/plasma/wallpapers/io.github.tidybitz.livemap.wallpaper/contents/helper/livemap-helper.py; '
        + '[ -f "$f" ] || { echo "helper not found: install the Live World Map wallpaper first" >&2; exit 3; }; python3 "$f" '
    readonly property string helper: "wallpaper's livemap-helper.py"
    property var items: []
    property var problems: []
    property string version: ""
    property string problem: ""
    property bool busy: false
    // The first answer after an install or a log-in can be a non-answer: the helper's files are being replaced under
    // it, or the wallpaper has not written its first caches. For the widget's first minute that is "still loading",
    // shown calmly and asked again in a few seconds - not a red "did not answer" in a new user's first ten seconds.
    // After the minute, or on the second failure, the real message shows.
    readonly property real bornAt: Date.now()
    property int softRetries: 0
    function softFail(message) {
        if (Date.now() - bornAt < 60000 && softRetries < 3) { softRetries += 1; softRetry.restart(); return; }
        problem = message;
    }
    Timer { id: softRetry; interval: 5000; onTriggered: root.refresh() }
    property var mode: ({})
    property int unread: 0
    property var checks: []                       // from `livemap-helper status`, for the Sources section of Map controls and the chips' dots
    property string statusVersion: ""
    property real statusAt: 0
    property bool statusBusy: false
    property string statusProblem: ""
    property real lastSeen: 0                     // newest event time the user has looked at
    readonly property string feedName: Plasmoid.configuration.QuakeFeed || "4.5_day"

    readonly property var kindIcon: ({ quake: "◎", storm: "☁", volcano: "△", fire: "♦", flood: "≋", tsunami: "〰", alert: "⚠", maritime: "⚓", launch: "↑", tfr: "▲", sat: "◆" })   // text fallbacks
    function kindIconUrl(kind) { return kind === "fire" || kind === "sat" || kind === "maritime" ? Qt.resolvedUrl("../icons/" + kind + ".svg") : "" }   // icons/<kind>.svg, drawn as a mask; the rest keep their glyph
    readonly property var kindName: ({ quake: "Earthquake", storm: "Storm", volcano: "Volcano", fire: "Wildfire", flood: "Flood", tsunami: "Tsunami", alert: "Air raid alert", maritime: "Maritime incident", launch: "Launch", tfr: "Flight restriction", sat: "Satellite" })
    // the Map controls chips: each live layer with the Status names of its sources (the same the wallpaper uses)
    readonly property var layerChips: [
        // the map's own layers first, then the live ones; `key` is the wallpaper setting a click writes (helper: widget --set)
        { layer: "daynight", name: "Day and night", key: "ShowDayNight", sources: [] },
        { layer: "countries", name: "Countries", key: "ShowBorders", sources: ["Borders (Natural Earth)"] },
        { layer: "rivers", name: "Rivers and lakes", key: "ShowRivers", sources: ["Borders (Natural Earth)"] },
        { layer: "zones", name: "Time zones", key: "ShowTimeZones", sources: ["Borders (Natural Earth)"] },
        { layer: "plates", name: "Tectonic plates", key: "ShowPlates", sources: ["Plate boundaries (PB2002)"] },
        { layer: "infra", name: "Oil and gas", key: "ShowInfra", sources: ["Oil and gas infrastructure (BSEE, OpenStreetMap)"] },
        { layer: "quakes", name: "Earthquakes", key: "ShowQuakes", sources: ["Earthquake feed (USGS)", "Earthquakes, secondary (EMSC)"] },
        { layer: "volcanoes", key: "ShowVolcanoes", name: "Volcanoes", sources: ["Volcanoes (Smithsonian / USGS)", "Eruption database (Smithsonian)", "Weekly report page (Smithsonian)", "Volcano alert levels (USGS)", "Volcano alert levels (GeoNet)", "Volcano alert levels (JMA)", "Ash advisories (Washington VAAC)"] },
        { layer: "storms", key: "ShowStorms", name: "Storms", sources: ["Storms (GDACS)", "Storms, secondary (NHC)", "Storms, secondary (JTWC)"] },
        { layer: "fires", key: "ShowFires", name: "Wildfires", sources: ["Wildfires (GDACS)", "US fire incidents (NIFC)", "Canadian fires (CWFIS)", "European burnt areas (EFFIS)", "Fire hotspots (NASA FIRMS)"] },
        { layer: "floods", key: "ShowFloods", name: "Floods", sources: ["Floods (GDACS)", "US flood alerts (NWS)", "European warnings (MeteoAlarm)", "Canadian alerts (Environment Canada)", "England flood warnings (Environment Agency)"] },
        { layer: "tsunami", key: "ShowTsunami", name: "Tsunami", sources: ["Tsunami bulletins (PTWC / NTWC)"] },
        { layer: "alerts", key: "ShowAirAlerts", name: "Air raid alerts", sources: ["Air raid alerts (alerts.in.ua)"] },
        { layer: "maritime", key: "ShowMaritime", name: "Maritime incidents", sources: ["Maritime incidents (UKMTO)", "Maritime incidents (MDAT-GoG)", "Maritime incidents (ReCAAP)"] },
        { layer: "sats", key: "ShowSats", name: "Satellites", sources: ["Satellite elements (CelesTrak)"] },
        { layer: "launches", key: "ShowLaunches", name: "Launches", sources: ["Launches (The Space Devs)"] },
        { layer: "tfr", key: "ShowTfr", name: "Flight restrictions", sources: ["Flight restrictions (FAA TFRs)"] },
        { layer: "network", key: "ShowNetwork", name: "Network", sources: ["Connections (ss)", "GeoIP database (DB-IP)"] } ]
    function layerHealth(layer) {                 // "", ok, warn or error: the worst of the layer's sources in the last status check
        var chip = layerChips.find(function (c) { return c.layer === layer; });
        if (!chip || checks.length === 0) return "";
        var ok = 0, bad = 0, warn = 0;
        for (var i = 0; i < chip.sources.length; i++) {
            var c = checks.find(function (x) { return x.name === chip.sources[i]; });
            if (!c) continue;
            if (c.state === "error") bad++; else if (c.state === "warn") warn++; else ok++;
        }
        if (ok + bad + warn === 0) return "";
        if (bad > 0) return ok > 0 ? "warn" : "error";
        return warn > 0 ? "warn" : "ok";
    }
    readonly property var layerOf: ({ quake: "quakes", storm: "storms", volcano: "volcanoes", fire: "fires", flood: "floods", tsunami: "tsunami", alert: "alerts", maritime: "maritime", launch: "launches", tfr: "tfr", sat: "sats" })
    property int cloudLevel: -1                   // the wallpaper's cloud opacity setting (-1: not known yet)
    // a chip or the cloud slider writes the wallpaper's own setting (helper: widget --set); until the wallpaper has
    // reported the change back (a second or two) the chip shows what was asked, so a click answers at once
    property var pending: ({})
    function setWallpaper(key, value) {
        var p = Object.assign({}, pending); p[key] = value; pending = p;
        setExec.connectSource(helperShell + "widget --set " + key + "=" + value + " # " + Date.now());
        pendingClear.restart();
    }
    // an asked-for value stays until the wallpaper reports it back (settled() drops it then); 20 s is the safety net
    Timer { id: pendingClear; interval: 20000; onTriggered: root.pending = ({}) }
    Exec { id: setExec; onNewData: (source, data) => { refreshSoon.restart(); refreshAgain.restart(); } }
    Timer { id: refreshSoon; interval: 1200; onTriggered: root.refresh() }
    Timer { id: refreshAgain; interval: 3500; onTriggered: root.refresh() }
    function settled(layers, cloudLevel) {         // the wallpaper's report: forget what it now agrees with
        var p = Object.assign({}, pending), changed = false;
        for (var key in p) {
            var chip = layerChips.find(function (c) { return c.key === key; });
            var reported = key === "CloudOpacity" ? cloudLevel : key === "ShowClouds" ? (layers !== null && layers.indexOf("clouds") >= 0)
                         : chip && layers !== null ? layers.indexOf(chip.layer) >= 0 : undefined;
            if (reported !== undefined && reported === p[key]) { delete p[key]; changed = true; }
        }
        if (changed) pending = p;
    }
    property var layers: null                     // the event layers the wallpaper shows (layers.json via the feed); null until it has said
    property int saving: 0                        // what the wallpaper holds back: 0 nothing, 1 animations paused, 2 live layers off
    property var pulsing: []                      // the layers keeping the map's pulse clock running (layers.json via the feed)
    property int mapFps: 0
    property string savingWhy: ""                 // and why: "load guard: CPU 63 %, GPU ?", "on battery", "paused from the widget"
    readonly property string savingText: saving === 0 ? "" : (saving === 2 ? "Live layers off on the map" : "Animations paused on the map") + (savingWhy ? " \u00b7 " + savingWhy : "")
    property var alertStrip: ({ hours: 6, rows: [] })   // the air raid alerts of the last hours, one row per oblast (the strip under the group header)
    property var ages: ({})                       // minutes since each kind's source was last read: "as of", so an empty kind says whether it was reached
    function asOf(k) { var m = ages[k]; return m === undefined ? "no data yet" : m < 1.5 ? "as of now" : m < 90 ? "as of " + Math.round(m) + " min ago" : "as of " + (m / 60).toFixed(m < 600 ? 1 : 0) + " h ago"; }
    function wanted(kind) {
        var c = Plasmoid.configuration;
        var own = kind === "quake" ? c.ShowQuakes : kind === "volcano" ? c.ShowVolcanoes : kind === "storm" ? c.ShowStorms
                : kind === "fire" ? c.ShowFires : kind === "flood" ? c.ShowFloods : kind === "tsunami" ? c.ShowTsunami : kind === "alert" ? c.ShowAlerts : kind === "maritime" ? c.ShowMaritime : kind === "launch" ? c.ShowLaunches : kind === "tfr" ? c.ShowTfr : kind === "sat" ? c.ShowSats : true;
        if (!own) return false;
        if (c.FollowMap && layers !== null && layerOf[kind]) return layers.indexOf(layerOf[kind]) >= 0;   // only what the map shows
        return true;
    }
    // ---- notification sound: one per refresh, for a severe event arriving or a launch in its last minutes ----
    property var alerted: ({})                    // keys already sounded for (or on the list when the widget started)
    property bool primed: false
    function soundCommand() {
        var c = Plasmoid.configuration, id = c.Sound || "none";
        var f = id === "custom" ? String(c.SoundFile || "").trim() : String(Qt.resolvedUrl("../sounds/" + id + ".wav")).replace(/^file:\/\//, "");
        if (id === "none" || !/^(pop|chime|zing|custom)$/.test(id) || f === "") return "";
        var q = "'" + f.replace(/'/g, "'\\''") + "'";
        return "f=" + q + "; pw-play \"$f\" 2>/dev/null || paplay \"$f\" 2>/dev/null || aplay -q \"$f\" 2>/dev/null";
    }
    function alertKeys() {
        var c = Plasmoid.configuration, out = [], mins = Math.max(1, c.SoundLaunchMinutes || 15) * 60;
        for (var i = 0; i < items.length; i++) {
            var it = items[i];
            if (it.pin || !wanted(it.kind)) continue;
            if (c.SoundSevere && !it.future && (it.level || 0) >= 3 && isNew(it)) out.push(it.key || (it.kind + ":" + it.when));
            if (c.SoundLaunch && it.future && it.when - nowSec <= mins && it.when - nowSec > -120) out.push("soon:" + (it.key || it.when));
        }
        return out;
    }
    function alertCheck() {
        var keys = alertKeys(), fresh = false, seen = alerted;
        for (var i = 0; i < keys.length; i++) {
            if (!seen[keys[i]]) { seen[keys[i]] = true; fresh = true; }
        }
        alerted = seen;
        if (!primed) { primed = true; return; }     // what was there when the widget started is not news
        var cmd = soundCommand();
        if (fresh && cmd !== "") exec.connectSource(cmd + " # " + Date.now());
    }
    readonly property int sortMode: Plasmoid.configuration.SortMode      // 0 newest, 4 oldest, 1 severity, 2 kind, 3 soonest launch
    // Past events: 0 live (what is on the map now), 1 past 24 h, 2 past 7 days, 3 past 30 days, 4 custom dates.
    // Answered from the helper's history.json, which keeps everything the feed has shown for 90 days.
    property int range: 0
    property var pastItems: []
    property bool pastBusy: false
    property real historyFrom: 0
    property string fromText: ""                  // custom range, "YYYY-MM-DD"
    property string toText: ""
    function parseDay(t, endOfDay) {
        var m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(String(t).trim());
        if (!m) return NaN;
        var d = new Date(+m[1], +m[2] - 1, +m[3], endOfDay ? 23 : 0, endOfDay ? 59 : 0, endOfDay ? 59 : 0);
        return d.getTime() / 1000;
    }
    readonly property real rangeSince: range === 1 ? nowSec - 86400 : range === 2 ? nowSec - 7 * 86400 : range === 3 ? nowSec - 30 * 86400
                                     : range === 4 ? parseDay(fromText, false) : 0
    readonly property real rangeUntil: range === 4 ? parseDay(toText, true) : nowSec
    readonly property bool rangeValid: range < 4 || (!isNaN(rangeSince) && !isNaN(rangeUntil) && rangeSince <= rangeUntil)
    function refreshPast() {
        if (range === 0 || !rangeValid) return;
        pastBusy = true;
        exec.connectSource(helperShell + "feed --feed " + feedName + (Plasmoid.configuration.FollowMap ? " --on-map" : "") + " --limit 500 --since " + Math.floor(rangeSince) + " --until " + Math.ceil(rangeUntil) + " # " + Date.now());
    }
    onRangeChanged: { pastItems = []; refreshPast(); }
    readonly property real newSeconds: Math.max(1, Plasmoid.configuration.NewMinutes) * 60
    property real nowSec: Date.now() / 1000
    // Links come from the feeds: only plain web links are ever handed to the browser or a player.
    function webUrl(u) { u = String(u || "").trim(); return /^https?:\/\/[^\s'"<>]+$/.test(u) ? u : "" }
    function openWeb(u) { u = webUrl(u); if (u !== "") Qt.openUrlExternally(u) }
    // a launch slides into its last minutes between two refreshes: look again every minute, no helper call
    Timer { interval: 60000; running: Plasmoid.configuration.SoundLaunch && (Plasmoid.configuration.Sound || "none") !== "none"; repeat: true
            onTriggered: { root.nowSec = Date.now() / 1000; root.alertCheck(); } }
    Timer { interval: 30000; running: root.inFront; repeat: true; onTriggered: {
        root.nowSec = Date.now() / 1000;
        if (root.mode.full && root.mode.full_until && root.nowSec >= root.mode.full_until) root.refreshMode();   // the helper drops a timed full-speed override when it is over
    } }
    // new: first seen by this computer within the window (a quake reported late is news when it arrives)
    function isNew(it) { return !it.pin && !it.future && !it.nonew && root.nowSec - (it.seen || it.when) < root.newSeconds }
    function isSoon(it) { return !!it.future && it.when - root.nowSec < 3600 && it.when - root.nowSec > -1800 }
    readonly property var kindOrder: ({ tsunami: 0, alert: 1, maritime: 2, launch: 3, storm: 4, flood: 5, volcano: 6, quake: 7, fire: 8, sat: 9 })
    // The list's model is a JS array, and a new array tears every delegate down and sends the scroll to the top.
    // So the sort must not read the clock (which ticks every 30 s): what it needs from it - which launches are inside
    // their last hour - comes through this string, which the clock re-evaluates but which only changes value when a
    // launch enters or leaves that hour. Everything else that follows the clock (NEW badges, "in 12 min") lives in
    // the delegates, where a change repaints a label instead of rebuilding the list.
    readonly property string soonKeys: (range > 0 ? pastItems : items).filter(isSoon).map(function (it) { return it.key || it.title; }).join("|")
    readonly property var shown: (function () {
        var list = (range > 0 ? pastItems : items).filter(function (it) { return wanted(it.kind); });
        var mode = sortMode;
        var soon = {};
        soonKeys.split("|").forEach(function (k) { if (k) soon[k] = true; });
        // "newest" and "oldest" are the event's own clock (a quake reported late sits at its hour, with its NEW
        // badge for having just arrived); the secondary order elsewhere is news - when this computer first saw the
        // event or its latest change, the helper's `updated`. Upcoming launches go after the past events, soonest
        // first ("Soonest launch first" puts them on top).
        function news(it) { return it.updated || it.seen || it.when; }
        list.sort(function (a, b) {
            // whatever the order, a launch inside its last hour goes to the very top; the pinned satellites,
            // in orbit for years and never news, go last
            var sa = soon[a.key || a.title] ? 0 : a.pin ? 2 : 1, sb = soon[b.key || b.title] ? 0 : b.pin ? 2 : 1;
            if (sa !== sb) return sa - sb;
            if (mode === 1) { if ((b.level || 0) !== (a.level || 0)) return (b.level || 0) - (a.level || 0); return news(b) - news(a); }
            if (mode === 2) { var ka = kindOrder[a.kind] || 9, kb = kindOrder[b.kind] || 9; if (ka !== kb) return ka - kb; return news(b) - news(a); }
            if (mode === 3) { var fa = a.future ? 0 : 1, fb = b.future ? 0 : 1; if (fa !== fb) return fa - fb; return a.future ? a.when - b.when : news(b) - news(a); }
            var ua = a.future ? 1 : 0, ub = b.future ? 1 : 0;              // past events first, upcoming after
            if (ua !== ub) return ua - ub;
            if (ua) return a.when - b.when;
            return mode === 4 ? (a.when - b.when || news(a) - news(b)) : (b.when - a.when || news(b) - news(a));
        });
        return list;
    })()
    // ---- groups: one collapsible block per kind, with a count and the one fact that matters ----------------
    readonly property bool grouped: Plasmoid.configuration.Grouped
    readonly property var kindPlural: ({ tsunami: "Tsunami bulletins", alert: "Air raid alerts", maritime: "Maritime incidents", launch: "Launches", tfr: "Flight restrictions", storm: "Storms", flood: "Floods", volcano: "Volcanoes", quake: "Earthquakes", fire: "Wildfires", sat: "Satellites" })
    property var closed: ({})                     // kinds folded away, by the user; the header stays
    readonly property var kindList: ["tsunami", "alert", "maritime", "launch", "tfr", "storm", "flood", "volcano", "quake", "fire", "sat"]
    function toggleKind(k) { var c = Object.assign({}, closed); if (c[k]) delete c[k]; else c[k] = true; closed = c; }
    readonly property bool anyOpen: rows.some(function (r) { return r.head && r.open; })
    function toggleAll() {
        var c = {};
        if (anyOpen) for (var i = 0; i < kindList.length; i++) c[kindList[i]] = true;
        closed = c;
    }
    // kinds the widget's own boxes want but the map has switched off (with "only the kinds the wallpaper shows")
    readonly property var hiddenKinds: (function () {
        var src = range > 0 ? pastItems : items, out = {};
        for (var i = 0; i < src.length; i++) {
            var k = src[i].kind, c = Plasmoid.configuration;
            var own = k === "quake" ? c.ShowQuakes : k === "volcano" ? c.ShowVolcanoes : k === "storm" ? c.ShowStorms : k === "fire" ? c.ShowFires : k === "flood" ? c.ShowFloods : k === "tsunami" ? c.ShowTsunami : k === "alert" ? c.ShowAlerts : k === "maritime" ? c.ShowMaritime : k === "launch" ? c.ShowLaunches : k === "tfr" ? c.ShowTfr : k === "sat" ? c.ShowSats : true;
            if (own && !wanted(k)) out[k] = (out[k] || 0) + 1;
        }
        return Object.keys(out).map(function (k) { return { kind: k, count: out[k] }; });
    })()
    readonly property var problemWords: ({ quake: "quakes", storm: "storms", volcano: "volcano", fire: "fire", flood: "flood", tsunami: "tsunami", alert: "air alerts", maritime: "maritime", launch: "launch", tfr: "flight restrictions", sat: "sat" })
    function emptyFact(k) {
        var w = problemWords[k] || k, p = problems.find(function (t) { return String(t).toLowerCase().indexOf(w) === 0; });
        return p ? "source not answering" : (k === "flood" ? "none at the map's level" : "none right now");
    }
    // the small stamp at the right end of a group's header: when its source was last read, orange when that is
    // long ago or the source is not answering (the facts stay in the header's middle)
    function kindProblem(k) { var w = problemWords[k] || k; return !!problems.find(function (t) { return String(t).toLowerCase().indexOf(w) === 0; }); }
    function kindStamp(k) { var m = ages[k]; return m === undefined ? "no data" : m < 1.5 ? "just now" : m < 90 ? Math.round(m) + " min ago" : (m / 60).toFixed(m < 600 ? 1 : 0) + " h ago"; }
    // what counts as stale depends on how often the source is read: orbits once a day, launches hourly, the rest minutes
    readonly property var staleAfter: ({ sat: 36 * 60, launch: 3 * 60, tfr: 3 * 60 })
    function kindStale(k) { var m = ages[k]; return m === undefined || m > (staleAfter[k] || 60) || kindProblem(k); }
    function kindFact(k, list) {
        if (list.length === 0) return emptyFact(k);
        if (k === "launch") { var next = list.filter(function (it) { return it.future && it.when > nowSec; }).sort(function (a, b) { return a.when - b.when; })[0]; return next ? "next " + ago(next.when) : ""; }
        if (k === "tfr") { var inForce = list.filter(function (it) { return !it.future; }).length; return inForce ? inForce + " in force" : "none in force yet"; }
        if (k === "quake") { var top = 0; for (var i = 0; i < list.length; i++) { var m = parseFloat(String(list[i].title).replace(/^M/, "")); if (m > top) top = m; } return top > 0 ? "strongest M" + top.toFixed(1) : ""; }
        if (k === "storm") { var live = list.filter(function (it) { return !/no longer tracked/.test(it.title); }).length; return live + " active"; }
        if (k === "fire") { var big = list.filter(function (it) { return (it.level || 0) >= 3; }).length, hot = list.filter(function (it) { return /^Fire hotspots/.test(it.title); }).length; return [big ? big + " over 10k ha" : "", hot ? hot + " hotspot clusters" : ""].filter(function (t) { return t !== ""; }).join(" · "); }
        if (k === "alert") { var sev = list.filter(function (it) { return (it.level || 0) >= 3; }).length; return list.length + " oblast" + (list.length === 1 ? "" : "s") + (sev ? " · " + sev + " beyond air raid" : ""); }
        if (k === "flood") { var red = list.filter(function (it) { return (it.level || 0) >= 3; }).length; return red ? red + " red" : ""; }
        if (k === "tsunami") { var th = list.filter(function (it) { return (it.level || 0) >= 2; }).length; return th ? th + " threat" + (th > 1 ? "s" : "") + " active" : "no threat"; }
        if (k === "maritime") { var att = list.filter(function (it) { return (it.level || 0) >= 2; }).length, day = list.filter(function (it) { return nowSec - it.when < 86400; }).length; return [att ? att + " attack" + (att > 1 ? "s" : "") : "", day ? day + " in the past day" : ""].filter(function (t) { return t !== ""; }).join(" · ") || "advisories only"; }
        if (k === "sat") return "live on the map";
        return "";
    }
    readonly property var rows: (function () {
        if (!grouped) return shown;
        var out = [], byKind = {};
        for (var i = 0; i < shown.length; i++) (byKind[shown[i].kind] = byKind[shown[i].kind] || []).push(shown[i]);
        var hidden = {};
        for (var h = 0; h < hiddenKinds.length; h++) hidden[hiddenKinds[h].kind] = hiddenKinds[h].count;
        for (var k = 0; k < kindList.length; k++) {
            var kind = kindList[k], list = byKind[kind] || [];
            // a kind the map shows keeps its header even with nothing to list, saying none (or that its source is down)
            if (list.length === 0 && !hidden[kind] && !(wanted(kind) && layers !== null && layerOf[kind] && layers.indexOf(layerOf[kind]) >= 0)) continue;
            var open = list.length > 0 && !closed[kind];
            // the header's fact ("next in 3 h", "4 in the past day") reads the clock, so the header computes it itself
            out.push({ head: true, kind: kind, count: hidden[kind] || list.length, hidden: !!hidden[kind] && list.length === 0, items: list, open: open });
            if (open && kind === "alert" && alertStrip.rows && alertStrip.rows.length > 0) out.push({ strip: true, kind: "alert", key: "strip:alert" });
            if (open) out = out.concat(list);
        }
        return out;
    })()
    property var openFacilities: ({})             // storms whose facility lists are unfolded, by key
    function toggleFacilities(key) { var o = Object.assign({}, openFacilities); if (o[key]) delete o[key]; else o[key] = true; openFacilities = o; }
    // Facilities as chips: "✓ crossed 23 · MC 807 A, Thunder Horse, +21"; the full list in the tooltip.
    function facilityChips(f) {
        if (!f) return [];
        var out = [];
        function chip(list, crossed, label) {
            if (!list || list.length === 0) return;
            var n = 0, names = [], all = [];
            for (var i = 0; i < list.length; i++) {
                n += list[i].count || 1;
                all.push(list[i].name + (list[i].count ? "" : list[i].kind === "refinery" ? " (refinery)" : " (platform)"));
                if (!list[i].count && names.length < 2) names.push(list[i].name);
            }
            var rest = n - names.length;
            out.push({ crossed: crossed, text: (crossed ? "\u2713 " : "\u2192 ") + label + " " + n + (names.length ? " \u00b7 " + names.join(", ") + (rest > 0 ? ", +" + rest : "") : ""), all: (crossed ? "Crossed" : "In its path") + ":\n" + all.join("\n") });
        }
        chip(f.crossed, true, "crossed");
        chip(f.ahead, false, "ahead");
        return out;
    }
    // launches with a webcast, for the Live tab
    readonly property var webcasts: items.filter(function (it) { return it.kind === "launch" && it.videos && it.videos.length > 0; })
    // Rows under a storm for its facilities: a heading per group, then each named facility, unnamed ones counted.
    function facilityRows(f) {
        if (!f) return [];
        var rows = [];
        function group(list, crossed, label) {
            if (!list || list.length === 0) return;
            var n = 0;
            for (var i = 0; i < list.length; i++) n += list[i].count || 1;
            rows.push({ head: true, crossed: crossed, text: label + " · " + n + (n === 1 ? " facility" : " facilities") });
            var shown = 0;
            for (var j = 0; j < list.length; j++) {
                if (shown >= 40 && j < list.length - 1 && !list[j].count) {
                    var rest = 0;
                    for (var k = j; k < list.length; k++) rest += list[k].count || 1;
                    rows.push({ head: false, crossed: crossed, kind: "", text: "+" + rest + " more" });
                    break;
                }
                rows.push({ head: false, crossed: crossed, kind: list[j].kind, text: list[j].name + (list[j].count ? "" : list[j].kind === "refinery" ? " · refinery" : " · platform") });
                shown++;
            }
        }
        group(f.crossed, true, "Crossed");
        group(f.ahead, false, "In its path");
        return rows;
    }
    function ago(t) {
        var s = Date.now() / 1000 - t;
        if (s < 0) return "in " + (-s < 3600 ? Math.round(-s / 60) + " min" : -s < 172800 ? Math.round(-s / 3600) + " h" : Math.round(-s / 86400) + " d");
        return s < 3600 ? Math.max(1, Math.round(s / 60)) + " min ago" : s < 172800 ? Math.round(s / 3600) + " h ago" : Math.round(s / 86400) + " d ago";
    }

    Exec {
        id: exec
        onNewData: (source, data) => {
            disconnectSource(source);
            if (source.indexOf('" feed ') >= 0 && source.indexOf(" --since ") >= 0) {
                root.pastBusy = false;
                try {
                    var pr = JSON.parse(data.stdout);
                    if (pr.error) throw new Error(pr.error);              // the helper's own last line: stopped by its watchdog, or a crash
                    root.pastItems = pr.items || [];
                    root.historyFrom = pr.history_from || 0;
                } catch (e) {
                    console.warn("livemap widget: past events failed:", String(e && e.message ? e.message : e).slice(0, 120), "| stdout tail:", String(data.stdout || "").slice(-300).replace(/\n/g, " "), "| stderr:", String(data.stderr || "").slice(-300));
                    root.softFail("The helper did not answer for past events (" + String(e && e.message ? e.message : e).slice(0, 80) + "). Details: journalctl --user -b | grep \"livemap widget\"");
                }
            } else if (source.indexOf('" feed ') >= 0) {
                root.busy = false;
                root.lateRetries = 0;
                try {
                    var r = JSON.parse(data.stdout);
                    if (r.error) throw { helper: true, message: String(r.error) };   // keep the list we have; say what happened
                    console.info("livemap widget: feed answered", (r.items || []).length, "items in", Math.round((Date.now() - root.askedAt) / 100) / 10, "s", r.trace ? JSON.stringify(r.trace) : "");
                    if (root.eventList) root.eventList.keptY = root.eventList.contentY;   // the place in the list, put back once the new rows are laid out
                    root.items = r.items || [];
                    root.layers = r.layers === undefined ? null : r.layers;
                    root.cloudLevel = r.cloud_level === undefined || r.cloud_level === null ? -1 : r.cloud_level;
                    root.settled(root.layers, root.cloudLevel);
                    root.saving = r.saving || 0; root.savingWhy = r.why || ""; root.pulsing = r.pulsing || []; root.mapFps = r.fps || 0;
                    root.ages = r.ages || ({});
                    root.alertStrip = r.alert_strip || ({ hours: 6, rows: [] });
                    root.problems = r.problems || [];
                    root.version = r.version || "";
                    root.problem = "";
                    // the helper started a slow read in the background (launch notices, flight restrictions): look again when it is done
                    if (r.again_in > 0 && !againSoon.running) { againSoon.interval = Math.max(30, Math.min(300, r.again_in)) * 1000; againSoon.restart(); }
                    var newest = 0;
                    for (var i = 0; i < root.items.length; i++) if (!root.items[i].pin && !root.items[i].future && root.items[i].when > newest) newest = root.items[i].when;
                    root.unread = root.items.filter(function (it) { return !it.pin && !it.future && it.when > root.lastSeen && root.wanted(it.kind); }).length;
                    root.nowSec = Date.now() / 1000;
                    root.alertCheck();
                } catch (e) {
                    // the helper's own error line is shown as it is; anything else (an answer that could not be read, a
                    // crash's traceback) is said in one calm line, with the detail in the journal - never a screenful
                    // of red: `journalctl --user -b | grep "livemap widget"` has the exception and the answer's head and tail
                    var out = String(data.stdout || ""), err = String(data.stderr || "").trim();
                    var why = e && e.helper ? e.message
                            : err !== "" ? "the helper stopped with an error (" + err.split("\n").pop().slice(0, 120) + ")"
                            : out.trim() === "" ? "no answer (empty output)"
                            : "its answer could not be read (" + Math.round(out.length / 1024) + " KB, " + String(e && e.message ? e.message : e).slice(0, 80) + ")";
                    console.warn("livemap widget: feed failed after", Math.round((Date.now() - root.askedAt) / 100) / 10, "s:", why,
                                 "| stdout head:", out.slice(0, 300).replace(/\n/g, " "), "| stdout tail:", out.slice(-300).replace(/\n/g, " "), "| stderr:", err.slice(-300));
                    root.softFail("The helper did not answer: " + why + ". Details: journalctl --user -b | grep \"livemap widget\"");
                }
            } else if (source.indexOf('" mode ') >= 0) {
                try { root.mode = JSON.parse(data.stdout); } catch (e) {}
                refreshMode();
            } else if (source.indexOf('" power ') >= 0) {
                try {
                    var pw = JSON.parse(data.stdout);
                    root.mode = pw.mode || ({});
                    if (pw.layers !== undefined) {                                   // the wallpaper's switches, as it last reported them
                        root.layers = pw.layers;
                        root.cloudLevel = pw.cloud_level === undefined || pw.cloud_level === null ? -1 : pw.cloud_level;
                        root.settled(root.layers, root.cloudLevel);
                    }
                } catch (e) {}
            } else if (source.indexOf('" status --names') >= 0) {
                // the rows, before any check has run: each shows "checking" until its own answer arrives
                try {
                    var nm = JSON.parse(data.stdout);
                    if (root.checks.length === 0)
                        root.checks = (nm.names || []).map(function (n) { return { name: n, state: "", detail: "" }; });
                    root.statusVersion = nm.version || root.statusVersion;
                } catch (e) {}
            } else if (source.indexOf('" status ') >= 0) {
                root.statusBusy = false;
                try {
                    var st = JSON.parse(data.stdout);
                    if (st.error) throw new Error(st.error);
                    root.checks = st.checks || [];
                    root.statusVersion = st.version || "";
                    root.statusAt = Date.now() / 1000;
                    root.statusProblem = "";
                } catch (e) {
                    root.statusProblem = "The helper did not answer: " + String(data.stderr || data.stdout).trim().split("\n").pop();
                }
            }
        }
    }
    property real askedAt: 0
    function refresh(byHand) {
        busy = true;
        askedAt = Date.now();
        // a refresh by hand also renews the wallpaper's slow reads (launch notices, flight restrictions) when they are
        // stale; the timer's refreshes leave them to the wallpaper's hourly clock, so the sources see no extra traffic
        exec.connectSource(helperShell + "feed --feed " + feedName + (Plasmoid.configuration.FollowMap ? " --on-map" : "") + (byHand ? " --renew" : "") + " # " + Date.now());
    }
    // A spinner is an animation at the screen's frame rate for as long as it turns, and a flag that never clears
    // (a helper run cut short by a wallpaper reload or a plasmashell restart answers nothing) kept one turning for
    // hours - a steady tenth of a core, until the widget was removed and added back. So every "busy" has a watchdog:
    // past its time the flag drops, the list says the helper did not answer, and the next refresh runs as usual.
    // A run cut short answers nothing at all - a resume from sleep rebuilds the screen and the wallpaper, and
    // "QProcess: Destroyed while process is still running" in the journal is a helper run dying with it. So the
    // first silence is asked again by itself, twenty seconds on; only a second silence shows the red line.
    property int lateRetries: 0
    Timer { interval: 120000; running: root.busy; onTriggered: {
        root.busy = false;
        console.warn("livemap widget: feed gave no answer in two minutes" + (root.lateRetries < 1 ? "; asking again" : ""));
        if (root.lateRetries < 1) { root.lateRetries += 1; lateRetry.restart(); return; }
        root.problem = root.problem || "The helper did not answer in two minutes; refresh to try again";
    } }
    Timer { id: lateRetry; interval: 20000; onTriggered: if (!root.busy) root.refresh() }
    Timer { id: againSoon; interval: 90000; onTriggered: if (!root.busy) root.refresh() }   // one more look after a background read the helper started
    Timer { interval: 120000; running: root.pastBusy; onTriggered: root.pastBusy = false }
    Timer { interval: 180000; running: root.statusBusy; onTriggered: { root.statusBusy = false; root.statusProblem = root.statusProblem || "The checks did not finish in three minutes"; } }
    function refreshMode() { exec.connectSource(helperShell + "power # " + Date.now()) }
    // while Map controls is open, look every 10 s so a switch flipped on the settings page shows here too
    property int tab: 0                                   // the tab bar's index, mirrored here: the bar is created after these properties are first evaluated
    readonly property bool controlsOpen: inFront && tab === 3
    onControlsOpenChanged: if (controlsOpen) refreshMode()
    Timer { interval: 10000; running: root.controlsOpen; repeat: true; onTriggered: root.refreshMode() }
    function setMode(args) { exec.connectSource(helperShell + "mode " + args + " # " + Date.now()) }
    function checkStatus() {
        if (statusBusy) return;
        statusBusy = true;
        if (checks.length === 0) exec.connectSource(helperShell + "status --names # " + Date.now());   // rows first, answers later
        exec.connectSource(helperShell + "status --feed " + feedName + " # " + Date.now());
    }
    function markSeen() { lastSeen = Date.now() / 1000; unread = 0; }

    Component.onCompleted: { console.info("livemap widget: text size step", textStep, "scale", textScale, "- base", Kirigami.Theme.defaultFont.pointSize, "pt, small", Kirigami.Theme.smallFont.pointSize, "pt"); refresh(); refreshMode(); }
    Timer { interval: Math.max(1, Plasmoid.configuration.RefreshMinutes) * 60000; running: true; repeat: true; onTriggered: { root.refresh(); root.refreshPast(); } }
    onFeedNameChanged: refresh()
    onExpandedChanged: { if (root.expanded) { refresh(); refreshMode(); markSeen(); } else bubbleAway(bubbleRow); focusItem = null; focusWrite(true); }

    toolTipMainText: "Live World Map"
    toolTipSubText: unread > 0 ? unread + " new events" : (shown.length ? shown.length + " events" : "no events yet")
    switchWidth: Kirigami.Units.gridUnit * 18
    switchHeight: Kirigami.Units.gridUnit * 14

    // a small upper-case heading and a greyed note, as the Map controls tab uses them (inline components live at the root)
    component Heading: PC3.Label {
        font.bold: true; font.capitalization: Font.AllUppercase; font.letterSpacing: 0.5; font.pointSize: root.smallPt; opacity: 0.6
        Layout.topMargin: Kirigami.Units.smallSpacing
    }
    component Note: PC3.Label { Layout.fillWidth: true; wrapMode: Text.Wrap; opacity: 0.6; font.pointSize: root.smallPt }

    // ---- the preview bubble: what the feed knows about one event, beside the widget, after a short hover ----
    // 0 off (the plain link tooltip instead), 1 details, 2 details and the source's picture where it has one
    readonly property int previewMode: Plasmoid.configuration.Preview === undefined ? 2 : Plasmoid.configuration.Preview
    property var bubbleItem: ({})
    property Item bubbleRow: null
    // ---- the event under the pointer, told to the wallpaper: focus.ini in the data folder, which the wallpaper's
    // FocusLayer watches and rings the event on the map. Written through Qt's Settings (no process), once the
    // pointer has rested on a row for 150 ms and only when the target changed - a sweep down the list writes
    // nothing. Needs QtCore's Settings (Qt 6.2+); without it the map is simply not told.
    readonly property bool hoverHighlight: Plasmoid.configuration.HoverHighlight === undefined ? true : Plasmoid.configuration.HoverHighlight
    property var focusItem: null
    property string focusLast: ""
    function focusOn(it) { if (!hoverHighlight) return; focusItem = it; focusSend.restart(); }
    // The ring stays as long as the event's bubble shows: crossing from the row into the bubble (or pinning it)
    // is still looking at that event, so the row's goodbye and the list's are ignored while the bubble is up;
    // the bubble going away (bubbleHide, unpin) clears the ring itself.
    function focusOff(it) {
        if (bubble.visible && bubbleRow !== null && (it === null || it === bubbleItem)) return;
        if (focusItem === it || it === null) { focusItem = null; focusSend.restart(); }
    }
    function focusClear() { if (focusItem !== null) { focusItem = null; focusSend.restart(); } }
    function focusWrite(force) {
        var it = focusItem;
        var doc = { open: root.inFront && root.hoverHighlight, at: Math.round(Date.now() / 1000) };
        if (it && it.lat !== undefined && it.lat !== null && it.lon !== undefined && it.lon !== null) {
            doc.kind = it.kind; doc.lat = Number(it.lat); doc.lon = Number(it.lon); doc.key = String(it.key || "");
            doc.title = String(it.title || "").replace(/['\\]/g, "").substring(0, 80);
        }
        var json = JSON.stringify(doc).replace(/'/g, "");
        var same = json.replace(/"at":\d+/, "") === focusLast.replace(/"at":\d+/, "");
        if (same && !force) return;                                     // the pointer went nowhere new
        focusLast = json;
        if (focusStoreComp.status === Component.Ready) {
            var s = focusStoreComp.createObject(root, { location: root.focusUrl });
            if (s) { s.hover = json; if (typeof s.sync === "function") s.sync(); s.destroy(); return; }
        }
        console.warn("livemap widget: QtCore.Settings not available, the hover highlight cannot reach the map");
    }
    readonly property url focusUrl: StandardPaths.writableLocation(StandardPaths.GenericDataLocation) + "/livemap/focus.ini"
    Component { id: focusStoreComp; FocusStore {} }
    Timer { id: focusSend; interval: 150; onTriggered: root.focusWrite(false) }
    // the wallpaper treats a focus older than two minutes as gone (a crashed or closed widget must not leave a ring):
    // while a row stays hovered, the stamp is refreshed every minute
    Timer { interval: 60000; repeat: true; running: root.focusItem !== null; onTriggered: root.focusWrite(true) }
    onHoverHighlightChanged: focusSend.restart()
    property string selectedKey: ""                    // the row last clicked, highlighted
    property var eventList: null                       // the Events list view (its id is out of reach from the feed handler: it lives in a nested scope)
    // A click pins the bubble: it stays while the pointer wanders (reading a long notice, scrolling its box) and other
    // rows' hovers do nothing; it lets go on a scroll of the list, a click on another row or on the widget's blank
    // space, the bubble's own x, or Escape. Hover is a peek, a click is a pin - the same rule as the radar's.
    property bool pinned: false
    // A peek is a tooltip window (no focus, never in the way); a pinned bubble is an applet popup, like the radar's
    // window, so a click anywhere else - the desktop, another window, a menu - deactivates it and it lets go
    // The pinned bubble is shown a few frames after the click, not in the same call: shown at once, the window is
    // sized to a layout that has not settled (the picture and the facts still laying out), and a popup window on
    // Wayland keeps that first size - a cut-short bubble with a scroll bar, until the next row re-made it.
    function bubbleNow(row, it) {
        pinned = false; bubbleFor(row, it); bubbleTimer.stop(); bubbleHide.stop();
        bubble.visible = false; bubble.type = PlasmaCore.Dialog.AppletPopup; bubble.hideOnWindowDeactivate = true;
        pinned = true; pinShow.restart();
    }
    Timer { id: pinShow; interval: 80; onTriggered: if (root.pinned && root.bubbleRow) { bubbleScroll.contentY = 0; root.placeBubble(); bubble.visible = true; bubbleScroll.forceActiveFocus(); } }
    // A pinned bubble lets go when the user has gone elsewhere: when neither the desktop's window nor the bubble's
    // own is the active one (another window, a menu, another desktop). Checked a moment after either changes,
    // because activation moves from one to the other when the bubble opens.
    readonly property var deskWindow: root.Window.window
    Connections { target: root.deskWindow; function onActiveChanged() { awayCheck.restart(); } }
    Connections { target: bubble; function onActiveChanged() { awayCheck.restart(); } }
    Timer { id: awayCheck; interval: 150; onTriggered: if (root.pinned && !(root.deskWindow && root.deskWindow.active) && !bubble.active) root.unpin() }
    function unpin() {
        if (!pinned) return;
        pinned = false; bubbleTimer.stop(); bubbleHide.stop(); pinShow.stop();
        bubble.visible = false; bubble.hideOnWindowDeactivate = false; bubble.type = PlasmaCore.Dialog.Tooltip;
        bubbleRow = null; bubbleBody.zoom = false; bubbleBody.grow = 0; selectedKey = "";
    }
    function bubbleFor(row, it) { if (pinned) return; bubbleHide.stop(); if (bubbleRow !== row) { bubbleBody.zoom = false; bubbleBody.grow = 0; } bubbleRow = row; bubbleItem = it || ({}); bubbleTimer.restart(); }
    // leaving the row does not close the bubble at once: the pointer gets a moment to cross into it (to hover the
    // picture and enlarge it, or to select the notice's text); once it leaves the bubble too, it closes
    function bubbleAway(row) { if (pinned) return; if (bubbleRow === row) { bubbleTimer.stop(); bubbleHide.restart(); } }
    // the pointer has left the widget altogether: unless it is heading for the bubble (out of the widget's side the
    // bubble is on), there is nothing to cross into, so the bubble goes at once rather than after the grace period
    function bubbleLeft(lastX) {
        if (pinned) return;
        var towards = bubble.location === PlasmaCore.Types.RightEdge ? lastX < Kirigami.Units.gridUnit : lastX > full.width - Kirigami.Units.gridUnit;
        if (towards) { bubbleAway(bubbleRow); return; }
        bubbleTimer.stop(); bubbleHide.stop(); bubble.visible = false; bubbleRow = null; bubbleBody.zoom = false; bubbleBody.grow = 0;
    }
    // no bubble while the list is moving under the wheel: it opens once the list has rested for a moment
    Timer { id: listRest; interval: 400 }
    Timer { id: bubbleTimer; interval: 550; onTriggered: { if (listRest.running) { bubbleTimer.restart(); return; } if (root.bubbleRow) { bubbleScroll.contentY = 0; root.placeBubble(); bubble.visible = true; } } }
    // The bubble sits beside the widget with the middle of its picture level with the row, so the pointer slides
    // straight across into the picture. Plasma places a dialog centred on its visual parent and keeps it on the
    // screen, and on Wayland only Plasma can place a window at all - so the bubble's visual parent is a row-wide,
    // one-pixel anchor moved to where the bubble's centre should be, worked out from where the picture sits.
    Item { id: bubbleAnchor; width: 1; height: 1; opacity: 0 }           // as wide as the row, so Plasma's flip to the other side lands beside the widget
    function placeBubble() {
        var row = root.bubbleRow;
        if (!row) return;
        var p = row.mapToItem(root, 0, 0);
        bubbleAnchor.x = Math.round(p.x); bubbleAnchor.width = Math.max(1, row.width);
        // the picture's middle, measured in the bubble's window (a bubble with no picture: a little below its top)
        var mid = picture.visible && picture.height > 0 ? picture.mapToItem(bubbleScroll, 0, picture.height / 2).y : Kirigami.Units.gridUnit * 2;
        bubbleAnchor.y = Math.round(p.y + row.height / 2 - Math.max(0, Math.min(bubble.height, mid)) + bubble.height / 2);
        // which side of the screen the widget is on decides the side the bubble pops out at: Plasma lays a dialog
        // on the side its location says the parent panel is, and a widget against the right edge needs the left
        // (on a desktop the containment's window is the screen, so item coordinates in it are screen coordinates)
        var screenW = root.Window.window ? root.Window.window.width : 0;
        var mine = root.mapToItem(null, root.width / 2, 0).x;
        bubble.location = screenW > 0 && mine > screenW / 2 ? PlasmaCore.Types.RightEdge : PlasmaCore.Types.LeftEdge;
        bubble.visualParent = null;                                           // the same parent again would not move it
        bubble.visualParent = bubbleAnchor;
    }
    Timer { id: bubbleHide; interval: 420; onTriggered: if (!bubbleBody.hovered && !root.pinned) { bubble.visible = false; root.bubbleRow = null; bubbleBody.zoom = false; bubbleBody.grow = 0; if (!full.hovered) root.focusClear(); } }
    PlasmaCore.Dialog {
        id: bubble
        type: PlasmaCore.Dialog.Tooltip
        location: PlasmaCore.Types.LeftEdge        // beside the widget (Plasma flips it to the other side at a screen edge); see placeBubble()
        backgroundHints: PlasmaCore.Dialog.SolidBackground   // opaque: a see-through bubble over the map is hard to read
        hideOnWindowDeactivate: false
        visible: false
        onVisibleChanged: if (!visible && root.pinned) root.unpin()          // a pinned bubble closed by a click elsewhere
        // The bubble scrolls when it is taller than the screen allows (a forty-county watch with the picture
        // enlarged, on a laptop): the wheel over it moves the content, and the enlarged picture keeps its full size
        mainItem: Flickable {
            id: bubbleScroll
            readonly property int maxHeight: Math.max(Kirigami.Units.gridUnit * 12, (root.Window.window ? root.Window.window.height : 100000) - Kirigami.Units.gridUnit * 3)
            width: bubbleBody.width
            height: Math.min(bubbleBody.implicitHeight, maxHeight)
            contentWidth: width; contentHeight: bubbleBody.implicitHeight
            clip: true; boundsBehavior: Flickable.StopAtBounds; interactive: contentHeight > height
            QQC2.ScrollBar.vertical: PC3.ScrollBar { }
            Keys.onEscapePressed: root.unpin()
            onHeightChanged: if (bubble.visible) root.placeBubble()          // taller or shorter (the enlarged picture): keep the picture at the row
            HoverHandler { onHoveredChanged: { bubbleBody.hovered = hovered; if (!hovered) bubbleHide.restart(); else bubbleHide.stop(); } }
            ColumnLayout {
                id: bubbleBody
                readonly property var it: root.bubbleItem
                readonly property var facts: it.facts || []
                // only the helper's own copy (a file:// path) is shown: plasmashell never fetches from the internet itself.
                // A picture the helper has not fetched yet (it fetches a few per feed run) shows as "fetching" until it has.
                readonly property string picture: root.previewMode >= 2 && String(it.image || "").indexOf("file://") === 0 ? it.image : ""
                readonly property bool pictureComing: root.previewMode >= 2 && !!it.image && picture === ""
                property bool hovered: false
                property bool zoom: false                   // the pointer is on the picture: the bubble widens and the picture fills it
                // how far the pointer has travelled across the picture, away from the side it came in on (the widget's
                // side), 0..1: the bubble grows with it, up to twice its width, and holds the largest size reached until
                // the pointer leaves the bubble - so the near side of a chart can be looked at without it shrinking
                property real grow: 0
                width: Math.round(Kirigami.Units.gridUnit * (zoom ? 22 + 22 * grow : 22) * root.textScale)     // the bubble grows with the text, so Larger does not just wrap more
                Behavior on width { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                height: implicitHeight                     // a layout does not size itself
                spacing: Kirigami.Units.smallSpacing
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    Rectangle {
                        Layout.preferredWidth: 9; Layout.preferredHeight: 9; radius: 5
                        color: bubbleBody.it.level >= 3 ? Kirigami.Theme.negativeTextColor : bubbleBody.it.level === 2 ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.highlightColor
                    }
                    PC3.Label { font.pointSize: root.pt; Layout.fillWidth: true; text: bubbleBody.it.title || ""; textFormat: Text.PlainText; font.bold: true; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight }
                    PC3.ToolButton { visible: root.pinned; icon.name: "window-close"; onClicked: root.unpin(); Accessible.name: "Close"; PC3.ToolTip.text: "Close (or scroll the list, click another row, or press Escape)"; PC3.ToolTip.visible: hovered
                                     Layout.preferredHeight: Kirigami.Units.iconSizes.small + 4; Layout.preferredWidth: Layout.preferredHeight }
                }
                PC3.Label { Layout.fillWidth: true; text: (root.kindName[bubbleBody.it.kind] || "") + (bubbleBody.it.detail ? " \u00b7 " + bubbleBody.it.detail : ""); textFormat: Text.PlainText; opacity: 0.7; wrapMode: Text.Wrap; font.pointSize: root.smallPt }
                Image {
                    id: picture
                    visible: bubbleBody.picture !== "" && status !== Image.Error
                    // A small bitmap (the package's satellite drawings are 384 px wide) is shown at its own size, centred,
                    // rather than stretched to a bubble that the Text size setting may have made wider than it; photographs
                    // and the helper's charts (720 px) fill the width as before.
                    readonly property bool small: !bubbleBody.zoom && status === Image.Ready && implicitWidth > 0 && implicitWidth < width * 0.85 && implicitWidth <= 400
                    Layout.fillWidth: true
                    Layout.preferredHeight: status === Image.Ready ? (small ? implicitHeight : Math.round(width * implicitHeight / Math.max(1, implicitWidth))) : Kirigami.Units.gridUnit * 4
                    source: bubbleBody.picture
                    fillMode: small ? Image.Pad : Image.PreserveAspectFit
                    // hovering the picture enlarges it: the bubble doubles in width and the picture fills it (a chart's
                    // roads and town names, a photo's detail); it shrinks back when the pointer leaves the bubble
                    HoverHandler {
                        id: pictureHover
                        property int fromSide: 0                                  // 1: came in from the left edge (the widget is to the left), -1: from the right
                        // the enlarged size is kept while the pointer is anywhere in the bubble (reading the text under
                        // the picture); it drops back only once the pointer has left the bubble (bubbleHide)
                        onHoveredChanged: {
                            if (!hovered || picture.status !== Image.Ready || bubbleBody.zoom) return;
                            bubbleBody.zoom = true; fromSide = point.position.x < picture.width / 2 ? 1 : -1; bubbleBody.grow = 0.35;   // a first step at once, so the hint's promise is kept
                        }
                        onPointChanged: {
                            if (!hovered || picture.width <= 0) return;
                            var x = point.position.x / picture.width;              // 0 at the left edge, 1 at the right
                            var travelled = fromSide > 0 ? x : 1 - x;              // away from the side the pointer came in on
                            bubbleBody.grow = Math.max(bubbleBody.grow, Math.min(1, Math.max(0, travelled * 1.6)));   // the full size two thirds of the way across; never back down while here
                        }
                    }
                    smooth: true; mipmap: bubbleBody.zoom
                    horizontalAlignment: Image.AlignHCenter; verticalAlignment: Image.AlignVCenter
                    asynchronous: true
                    cache: true
                    sourceSize.width: Kirigami.Units.gridUnit * 44
                    PC3.BusyIndicator { anchors.centerIn: parent; visible: picture.status === Image.Loading; running: visible && bubble.visible }
                    // the hint, until the pointer has found it: fades once the picture is enlarged
                    Rectangle {
                        anchors { left: parent.left; top: parent.top; margins: Kirigami.Units.smallSpacing }   // top left: the charts keep their key and scale bar at the bottom
                        visible: picture.status === Image.Ready && !picture.small
                        opacity: bubbleBody.zoom ? 0 : 0.75
                        Behavior on opacity { NumberAnimation { duration: 160 } }
                        radius: 3; color: "#000000"
                        width: hint.implicitWidth + Kirigami.Units.smallSpacing * 2; height: hint.implicitHeight + 2
                        PC3.Label { id: hint; anchors.centerIn: parent; text: "Hover to enlarge"; color: "#dddddd"; font.pointSize: Math.max(6, root.smallPt - 1) }
                    }
                }
                // a chart the helper has not drawn yet (it draws a few per refresh, so a burst of new ones takes a few)
                PC3.Label { visible: !bubbleBody.picture && !bubbleBody.pictureComing && !!bubbleBody.it.chart_pending; Layout.fillWidth: true; wrapMode: Text.Wrap; opacity: 0.6; font.pointSize: root.smallPt
                    text: "Chart on its way: the helper draws a few per refresh" }
                PC3.Label { visible: !bubbleBody.picture && !bubbleBody.pictureComing && !bubbleBody.it.chart_pending && !!bubbleBody.it.no_chart; Layout.fillWidth: true; wrapMode: Text.Wrap; opacity: 0.6; font.pointSize: root.smallPt
                    text: bubbleBody.it.no_chart || "" }
                PC3.Label { visible: bubbleBody.pictureComing; Layout.fillWidth: true; wrapMode: Text.Wrap; opacity: 0.6; font.pointSize: root.smallPt
                            text: "Picture on its way: the helper fetches a few per refresh from " + String(bubbleBody.it.image || "").replace(/^https?:\/\/([^/]+).*$/, "$1") }
                PC3.Label { visible: bubbleBody.picture !== "" && picture.status === Image.Ready && !!bubbleBody.it.picture_note; Layout.fillWidth: true; wrapMode: Text.Wrap; opacity: 0.6; font.pointSize: root.smallPt
                            // a photo from Commons links to its file page (the licence asks for the credit; the page has the rest)
                            textFormat: bubbleBody.it.picture_url ? Text.StyledText : Text.PlainText
                            text: bubbleBody.it.picture_url ? "<a href=\"" + bubbleBody.it.picture_url + "\" style=\"color:" + Kirigami.Theme.linkColor + "\">" + (bubbleBody.it.picture_note || "").replace(/&/g, "&amp;").replace(/</g, "&lt;") + "</a>" : (bubbleBody.it.picture_note || "")
                            onLinkActivated: function (link) { root.openWeb(link) }
                            HoverHandler { cursorShape: bubbleBody.it.picture_url ? Qt.PointingHandCursor : Qt.ArrowCursor } }
                PC3.Label { visible: bubbleBody.picture !== "" && picture.status === Image.Error; text: "The picture could not be loaded" + (bubbleBody.picture.indexOf("file://") === 0 ? " (the helper's copy is unreadable: Map controls > Sources > Bubble pictures)" : " from " + bubbleBody.picture.replace(/^https?:\/\/([^/]+).*$/, "$1")); opacity: 0.6; wrapMode: Text.Wrap; Layout.fillWidth: true; font.pointSize: root.smallPt }
                GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    rowSpacing: 1; columnSpacing: Kirigami.Units.largeSpacing
                    Repeater {
                        model: bubbleBody.facts
                        delegate: RowLayout {
                            required property var modelData
                            required property int index
                            Layout.row: index; Layout.column: 0
                            Layout.alignment: Qt.AlignTop | Qt.AlignRight
                            spacing: Kirigami.Units.smallSpacing
                            // a row that names a level (the counties under a flood warning, under a watch) carries the level's
                            // colour on the map as a fourth element: a dot beside the name, so the bubble reads like the map
                            Rectangle { visible: modelData.length > 3 && !!modelData[3]; width: 7; height: 7; radius: 3.5; color: modelData.length > 3 && modelData[3] ? modelData[3] : "transparent"; Layout.alignment: Qt.AlignVCenter }
                            PC3.Label { text: modelData[0]; opacity: 0.6; font.pointSize: root.smallPt }
                        }
                    }
                    Repeater {
                        model: bubbleBody.facts
                        delegate: Item {
                            id: factValue
                            required property var modelData
                            required property int index
                            Layout.row: index; Layout.column: 1
                            Layout.fillWidth: true
                            implicitHeight: Math.min(isList ? listGrid.implicitHeight : plain.implicitHeight, noteCap)
                            // a bulleted list (the counties of a flood watch, the areas of a tsunami bulletin) is laid out in
                            // two columns so forty names take twenty lines, not forty; anything else is one wrapping label
                            // a list may start with a heading line ("#rrggbb Flood Watch · 19 zones": the level's colour and name)
                            readonly property bool isList: /^(\u2022 |#[0-9a-f]{6} )/.test(String(modelData[1])) && String(modelData[1]).indexOf("\n") > 0
                            readonly property var items: isList ? String(modelData[1]).split("\n").map(function (l) { return l.replace(/^\u2022 /, ""); }) : []
                            // A long text (a whole NOTAM, a UKMTO report) or a long list (sixty counties) is boxed at ten lines
                            // and scrolls inside the box, so the bubble keeps a sane height; when the box has reached its end the
                            // wheel carries on to the bubble. The box has a faint back, so the block reads as one thing.
                            // ten lines, measured from the text itself (a TextEdit's font.pixelSize is -1 when its pointSize is set)
                            readonly property real noteCap: Math.round((plain.lineCount > 0 && plain.contentHeight > 0 ? plain.contentHeight / plain.lineCount : Kirigami.Units.gridUnit) * 10)
                            readonly property real fullHeight: isList ? listGrid.implicitHeight : plain.implicitHeight
                            readonly property bool boxed: fullHeight > noteCap
                            property real offset: 0
                            onBoxedChanged: offset = 0
                            clip: boxed
                            // a MouseArea's wheel (not a WheelHandler): inside a Flickable this is the reliable way to take the
                            // wheel, and wheel.accepted = false hands it on to the bubble when the box is at its end
                            MouseArea {
                                anchors.fill: parent
                                enabled: factValue.boxed
                                acceptedButtons: Qt.NoButton                                                     // clicks and hover pass through
                                onWheel: function (wheel) {
                                    var step = (wheel.angleDelta.y / 120) * factValue.noteCap * 0.3;             // three lines a notch
                                    var max = factValue.fullHeight - factValue.noteCap;
                                    var next = Math.max(0, Math.min(max, factValue.offset - step));
                                    if (next === factValue.offset) { wheel.accepted = false; return; }            // at an end: the bubble scrolls on
                                    factValue.offset = next; wheel.accepted = true;
                                }
                                z: 2                                                                             // over the text, so the wheel is seen first
                            }
                            Rectangle { visible: factValue.boxed; anchors.fill: parent; radius: 3; color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.05) }
                            Rectangle {                                                                              // the box's own scroll mark
                                visible: factValue.boxed; width: 3; radius: 1.5; opacity: 0.45; color: Kirigami.Theme.textColor
                                anchors.right: parent.right
                                height: Math.max(12, factValue.noteCap * factValue.noteCap / Math.max(1, factValue.fullHeight))
                                y: (factValue.noteCap - height) * (factValue.offset / Math.max(1, factValue.fullHeight - factValue.noteCap))
                            }
                            PC3.Label {
                                id: plain
                                visible: !factValue.isList
                                width: parent.width - (factValue.boxed ? 8 : 0)
                                y: -factValue.offset
                                // a time row carries its timestamp: "Sat 24 Oct 3:16 pm PST · 2 h ago", ticking with the widget's clock;
                                // every time row names the zone, since every time here is this computer's (and the rows line up)
                                readonly property bool timed: factValue.modelData.length > 2 && !!factValue.modelData[2]
                                text: factValue.modelData[1] + (timed ? " " + Qt.formatTime(new Date(factValue.modelData[2] * 1000), "t") + " \u00b7 " + root.ago(factValue.modelData[2]) : "")
                                textFormat: Text.PlainText; wrapMode: Text.Wrap; font.pointSize: root.smallPt
                            }
                            GridLayout {
                                id: listGrid
                                visible: factValue.isList
                                width: parent.width - (factValue.boxed ? 8 : 0)
                                y: -factValue.offset
                                columns: factValue.items.length > 4 ? 2 : 1
                                rowSpacing: 0; columnSpacing: Kirigami.Units.largeSpacing
                                Repeater {
                                    model: factValue.items
                                    delegate: RowLayout {
                                        required property var modelData
                                        required property int index
                                        readonly property bool heading: /^#[0-9a-f]{6} /.test(modelData)      // a level's line: dot, bold name, both columns
                                        Layout.fillWidth: true; Layout.alignment: Qt.AlignTop
                                        Layout.columnSpan: heading ? listGrid.columns : 1
                                        Layout.topMargin: heading && index > 0 ? Kirigami.Units.smallSpacing : 0
                                        spacing: Kirigami.Units.smallSpacing
                                        Rectangle { visible: heading; width: 7; height: 7; radius: 3.5; color: heading ? modelData.substring(0, 7) : "transparent"; Layout.alignment: Qt.AlignVCenter }
                                        PC3.Label {
                                            Layout.fillWidth: true
                                            text: heading ? modelData.substring(8) : "\u2022 " + modelData
                                            font.bold: heading; opacity: heading ? 0.85 : 1
                                            textFormat: Text.PlainText; wrapMode: Text.Wrap; font.pointSize: root.smallPt; elide: Text.ElideNone
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                PC3.Label { visible: bubbleBody.facts.length === 0; text: "Nothing more is known about this one."; opacity: 0.6; font.pointSize: root.smallPt }
                // when this record last changed here (the feed's own bookkeeping) and when its source was last read
                PC3.Label {
                    Layout.fillWidth: true; Layout.topMargin: Kirigami.Units.smallSpacing
                    visible: !bubbleBody.it.pin
                    textFormat: Text.PlainText; wrapMode: Text.Wrap; opacity: 0.55; font.pointSize: root.smallPt
                    text: (bubbleBody.it.updated ? "Record updated " + root.ago(bubbleBody.it.updated) : "")
                        + (bubbleBody.it.seen && bubbleBody.it.seen !== bubbleBody.it.updated ? " \u00b7 first seen " + root.ago(bubbleBody.it.seen) : "")
                        + (root.ages[bubbleBody.it.kind] !== undefined ? (bubbleBody.it.updated ? " \u00b7 " : "") + "source " + root.asOf(bubbleBody.it.kind).replace("as of now", "read just now").replace("as of ", "read ") : "")
                }
                PC3.Label {
                    visible: !!bubbleBody.it.url; Layout.fillWidth: true; elide: Text.ElideMiddle; font.pointSize: root.smallPt
                    text: "Open " + (root.webUrl(bubbleBody.it.url || "") || "") + " (click here, or the selected row again)"; textFormat: Text.PlainText
                    opacity: openHover.hovered ? 0.9 : 0.5; color: openHover.hovered ? Kirigami.Theme.linkColor : Kirigami.Theme.textColor
                    HoverHandler { id: openHover; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: root.openWeb(bubbleBody.it.url) }
                }
            }
        }
    }

    compactRepresentation: MouseArea {
        hoverEnabled: true
        onClicked: root.expanded = !root.expanded
        Kirigami.Icon { anchors.fill: parent; source: "globe"; active: parent.containsMouse }
        Rectangle {                                       // unread badge
            visible: root.unread > 0
            anchors { right: parent.right; top: parent.top }
            width: Math.max(badge.implicitWidth + 6, height); height: Math.round(Kirigami.Units.gridUnit * 0.9); radius: height / 2
            color: Kirigami.Theme.highlightColor
            PC3.Label { id: badge; anchors.centerIn: parent; text: root.unread; font.pointSize: root.smallPt; color: Kirigami.Theme.highlightedTextColor }
        }
    }

    // On the desktop the widget draws its own frame (Plasma's usual one), so the frame and what is in it fade
    // together once the pointer has been away for a while, and come back as it arrives; or hold one opacity, with
    // the fade off. In a panel the popup keeps Plasma's own background and is never faded.
    readonly property bool onDesktop: Plasmoid.formFactor === PlasmaCore.Types.Planar
    // on the desktop the full view is always in front of the user, whatever the popup flag says (it is not a popup)
    readonly property bool inFront: onDesktop || root.expanded
    Plasmoid.backgroundHints: onDesktop ? PlasmaCore.Types.NoBackground : PlasmaCore.Types.DefaultBackground
    // The stream on the desktop, off from the widget's own right-click menu too (the wallpaper takes no keys, so
    // Escape works only while the widget has the keyboard: see `full`)
    property bool streamOnDesktop: false           // mirrors liveTab.onDesktopStream, which lives inside the full representation
    Plasmoid.contextualActions: [
        PlasmaCore.Action {
            text: "Take the stream off the desktop"
            icon.name: "view-restore"
            visible: root.streamOnDesktop
            onTriggered: if (root.liveTabItem) root.liveTabItem.setDesktopStream(false)
        }
    ]
    property var liveTabItem: null
    fullRepresentation: Item {
        id: full

        // never narrower than the Events header row (count, two combos, Groups, two buttons): added at Plasma's
        // default size, a widget narrower than that spilt its rows past the frame
        readonly property real headWidth: eventsHeader.implicitWidth + Kirigami.Units.largeSpacing * 2
        Layout.minimumWidth: Math.max(Kirigami.Units.gridUnit * 22, headWidth) + frame.fixedMargins.left + frame.fixedMargins.right
        Layout.minimumHeight: Kirigami.Units.gridUnit * 18 + frame.fixedMargins.top + frame.fixedMargins.bottom
        Layout.preferredWidth: Math.max(Kirigami.Units.gridUnit * 26, headWidth) + frame.fixedMargins.left + frame.fixedMargins.right
        Layout.preferredHeight: Kirigami.Units.gridUnit * 28 + frame.fixedMargins.top + frame.fixedMargins.bottom
        clip: true
        readonly property real restOpacity: Math.max(5, Math.min(100, Plasmoid.configuration.IdleOpacity || 100)) / 100
        readonly property bool fades: root.onDesktop && Plasmoid.configuration.FadeIdle && restOpacity < 1
        property bool idle: false
        onFadesChanged: if (!fades) idle = false
        TapHandler { onTapped: root.unpin() }                 // a click on blank space (rows and buttons take their own) lets a pinned bubble go
        // Escape: a pinned bubble lets go; with none, the stream comes off the desktop (the wallpaper takes no keys,
        // so this works while the widget has the keyboard - it takes it when hovered while a stream is up)
        Keys.onEscapePressed: function (e) { if (root.pinned) root.unpin(); else if (root.streamOnDesktop && root.liveTabItem) root.liveTabItem.setDesktopStream(false); else e.accepted = false }
        HoverHandler {
            id: hover
            property real lastX: 0
            onPointChanged: if (hovered) lastX = point.position.x
            onHoveredChanged: { if (hovered) { full.idle = false; if (root.streamOnDesktop && !full.activeFocus) full.forceActiveFocus(); } else root.bubbleLeft(lastX); }
        }
        Timer { interval: Math.max(1, Plasmoid.configuration.IdleSeconds || 3) * 1000; running: full.fades && !hover.hovered; onTriggered: full.idle = true }
        opacity: !root.onDesktop ? 1 : full.fades ? (full.idle ? full.restOpacity : 1) : full.restOpacity
        Behavior on opacity { NumberAnimation { duration: full.idle ? 600 : 150; easing.type: Easing.InOutQuad } }
        KSvg.FrameSvgItem { id: frame; anchors.fill: parent; imagePath: "widgets/background"; visible: root.onDesktop }
        ColumnLayout {
            anchors.fill: parent
            // the frame's own margins plus a little air, so the text does not sit on the edge of the window
            anchors.leftMargin: (root.onDesktop ? frame.fixedMargins.left : 0) + Kirigami.Units.largeSpacing
            anchors.rightMargin: (root.onDesktop ? frame.fixedMargins.right : 0) + Kirigami.Units.largeSpacing
            anchors.topMargin: (root.onDesktop ? frame.fixedMargins.top : 0) + Kirigami.Units.smallSpacing
            anchors.bottomMargin: (root.onDesktop ? frame.fixedMargins.bottom : 0) + Kirigami.Units.largeSpacing
            spacing: Kirigami.Units.smallSpacing

            PC3.TabBar {
                id: tabs
                Layout.fillWidth: true
                PC3.TabButton { text: "Events" }
                PC3.TabButton { text: "Live" }
                PC3.TabButton { text: "Sky" }
                PC3.TabButton { text: "Map controls" }
                onCurrentIndexChanged: {
                    root.tab = currentIndex                        // mirrored on root: the bar is created after root's own bindings run
                    if (currentIndex === 3 && (root.checks.length === 0 || Date.now() / 1000 - root.statusAt > 300)) root.checkStatus()
                }
            }

            // ---- Events -------------------------------------------------------------
            ColumnLayout {
                visible: tabs.currentIndex === 0
                Layout.fillWidth: true; Layout.fillHeight: true
                spacing: Kirigami.Units.smallSpacing
                RowLayout {
                    id: eventsHeader
                    Layout.fillWidth: true
                    PC3.Label { font.pointSize: root.pt; text: root.shown.length + (root.range > 0 ? " past" : "") + " events"; opacity: 0.7; elide: Text.ElideRight }
                    FitCombo {                            // the groups already sort by kind; "By kind" (2) reads as newest first
                        Layout.fillWidth: true
                        model: ["Newest first", "Oldest first", "Most severe first", "Soonest launch first"]
                        currentIndex: root.sortMode === 4 ? 1 : root.sortMode === 1 ? 2 : root.sortMode === 3 ? 3 : 0
                        onActivated: function (i) { Plasmoid.configuration.SortMode = [0, 4, 1, 3][i] }
                    }
                    FitCombo {                            // which kinds: what the map shows (its Show switches), or every kind
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 7.5
                        model: ["On the map", "All events"]
                        currentIndex: Plasmoid.configuration.FollowMap ? 0 : 1
                        onActivated: function (i) { Plasmoid.configuration.FollowMap = i === 0; refreshSoon.restart() }
                        PC3.ToolTip.text: "On the map: only the kinds the wallpaper has switched on, and its earthquake feed (the same quakes it draws). All events: every kind, with the widget's own earthquake feed."; PC3.ToolTip.visible: hovered
                    }
                    FitCombo {
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 8
                        model: ["On the map now", "Past 24 hours", "Past 7 days", "Past 30 days", "Custom dates\u2026"]
                        currentIndex: root.range
                        onActivated: function (i) { root.range = i }
                        PC3.ToolTip.text: "Past events: everything the feed has shown, kept for 90 days, including what has left the map"; PC3.ToolTip.visible: hovered
                    }
                    PC3.ToolButton { icon.name: root.grouped ? "view-list-tree" : "view-list-details"; text: root.grouped ? "Groups" : "List"; display: PC3.AbstractButton.TextBesideIcon
                                     checkable: true; checked: root.grouped
                                     onToggled: Plasmoid.configuration.Grouped = checked
                                     PC3.ToolTip.text: root.grouped ? "In groups by kind (click for one list in the sort order)" : "One list in the sort order (click for groups by kind)"; PC3.ToolTip.visible: hovered }
                    PC3.ToolButton { visible: root.grouped; icon.name: root.anyOpen ? "collapse-all" : "expand-all"; onClicked: root.toggleAll()
                                     Accessible.name: root.anyOpen ? "Collapse every group" : "Expand every group"
                                     PC3.ToolTip.text: root.anyOpen ? "Collapse every group" : "Expand every group"; PC3.ToolTip.visible: hovered }
                    // the spinner sits on the button itself (its icon hidden meanwhile), so nothing in the row moves while it turns
                    PC3.ToolButton {
                        id: refreshButton
                        icon.name: "view-refresh"; enabled: !root.busy && !root.pastBusy; onClicked: { root.refresh(true); root.refreshPast(); }
                        PC3.ToolTip.text: "Refresh"; PC3.ToolTip.visible: hovered; Accessible.name: "Refresh the events"
                        readonly property bool turning: root.busy || root.pastBusy
                        contentItem: Item { implicitWidth: Kirigami.Units.iconSizes.smallMedium; implicitHeight: implicitWidth
                            Kirigami.Icon { anchors.fill: parent; source: "view-refresh"; visible: !refreshButton.turning; enabled: refreshButton.enabled }
                            PC3.BusyIndicator { anchors.centerIn: parent; width: Kirigami.Units.gridUnit * 1.2; height: width; visible: refreshButton.turning; running: visible && root.inFront } }
                    }
                }
                RowLayout {                                   // custom range
                    visible: root.range === 4
                    Layout.fillWidth: true
                    PC3.Label { font.pointSize: root.pt; text: "From" }
                    PC3.TextField { id: fromField; placeholderText: "YYYY-MM-DD"; text: root.fromText; Layout.preferredWidth: Kirigami.Units.gridUnit * 7; onAccepted: applyRange.clicked() }
                    PC3.Label { font.pointSize: root.pt; text: "to" }
                    PC3.TextField { id: toField; placeholderText: "YYYY-MM-DD"; text: root.toText; Layout.preferredWidth: Kirigami.Units.gridUnit * 7; onAccepted: applyRange.clicked() }
                    PC3.Button { id: applyRange; text: "Show"; icon.name: "view-filter"; onClicked: { root.fromText = fromField.text; root.toText = toField.text; root.refreshPast(); } }
                    PC3.Label { Layout.fillWidth: true; elide: Text.ElideRight; opacity: 0.6; font.pointSize: root.smallPt
                                text: !root.rangeValid && (root.fromText !== "" || root.toText !== "") ? "dates as YYYY-MM-DD, from before to" : "" }
                }
                PC3.Label {
                    visible: root.range > 0; Layout.fillWidth: true; wrapMode: Text.Wrap; opacity: 0.6; font.pointSize: root.smallPt
                    text: "Past events from this computer's own record, kept 90 days" + (root.historyFrom > 0 ? ", since " + Qt.formatDate(new Date(root.historyFrom * 1000), "d MMM yyyy") : "") + ". Sorted as chosen above."
                }
                PC3.Label { font.pointSize: root.pt; visible: root.problem !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText; text: root.problem; color: Kirigami.Theme.negativeTextColor }
                // while the list is empty something must fill the tab's height, or the tab bar and the header row float
                // mid-frame (a freshly added widget, still loading, looked broken); so the placeholder stays during loading
                PlasmaExtras.PlaceholderMessage {
                    readonly property bool loading: root.busy || root.pastBusy || softRetry.running || lateRetry.running
                    visible: root.shown.length === 0 && root.hiddenKinds.length === 0 && root.problem === ""
                    Layout.fillWidth: true; Layout.fillHeight: true; Layout.maximumHeight: 1e9   // may take the whole tab (see the Sky tab)
                    iconName: loading ? "" : root.range > 0 ? "view-history" : "globe"
                    text: loading ? "Loading events\u2026" : root.range > 0 ? "Nothing in this range" : "No events yet"
                    explanation: loading ? "The wallpaper is fetching its map data and asking every source - a minute or two on the first start. This list fills in by itself; nothing to do."
                                         : root.range > 0 ? "The record starts when this version first ran and only holds what the feed has shown since."
                                                          : "Is the Live World Map wallpaper installed and running? The widget reads its caches."
                    PC3.BusyIndicator { visible: parent.loading; running: visible; Layout.alignment: Qt.AlignHCenter; implicitWidth: Kirigami.Units.iconSizes.large; implicitHeight: implicitWidth }
                }
                PC3.ScrollView {
                    Layout.fillWidth: true; Layout.fillHeight: true
                    visible: root.shown.length > 0 || root.hiddenKinds.length > 0
                    ListView {
                        id: list
                        model: root.rows
                        spacing: 2
                        clip: true
                        // a refresh hands the view a new array, and a ListView given a new model goes back to the top: the
                        // place is kept by hand - the scroll position before, put back once the new rows are laid out
                        property real keptY: 0
                        Component.onCompleted: root.eventList = list
                        onModelChanged: { var y = keptY; Qt.callLater(function () { if (y > 0) list.contentY = Math.min(y, Math.max(0, list.contentHeight - list.height)); }); }
                        onContentYChanged: { root.unpin(); root.bubbleAway(root.bubbleRow); listRest.restart(); root.selectedKey = ""; }   // the row under the pointer changed: no stale bubble, none until the list rests; the selection goes
                        // The ring on the map must never outlive the hover. A row's own hoveredChanged is not enough: when the
                        // list is rebuilt under the pointer (a refresh, a countdown ticking, a sort), the hovered delegate is
                        // destroyed without saying goodbye, and the ring stayed on the map until another row was hovered.
                        // So the pointer leaving the whole list clears it, whatever the rows did in between.
                        HoverHandler { onHoveredChanged: if (!hovered) root.focusOff(null) }
                        delegate: Loader {
                            required property var modelData
                            required property int index
                            width: list.width
                            sourceComponent: modelData.head ? headerRow : modelData.strip ? stripRow : eventRow
                            onLoaded: { item.modelData = modelData; item.width = Qt.binding(function () { return list.width; }); }
                        }
                    }
                }
                // The air raid strip: under the group's header, one row per oblast that was under alert in the last
                // six hours, newest on the right - bright red for an alert still on (brightest when new or renewed),
                // dull red for one that ended, ochre for the frontline, on for days. The helper keeps the history.
                Component {
                    id: stripRow
                    Item {
                        property var modelData: ({})
                        readonly property var strip: root.alertStrip
                        readonly property real hours: strip.hours || 6
                        readonly property real now: strip.now || root.nowSec
                        readonly property real nameW: Kirigami.Units.gridUnit * 6.5
                        readonly property real tailW: Kirigami.Units.gridUnit * 2.6
                        implicitHeight: stripCol.implicitHeight + Kirigami.Units.smallSpacing * 2
                        // The pointer over the strip: a time (the fraction across the track column) and a row. The readout
                        // under the axis says what that moment looked like - how many oblasts were under alert and which -
                        // and, over a row, that oblast's span at the moment: since when, or when it cleared.
                        property real hoverFrac: -1
                        property int hoverRow: -1
                        readonly property real trackLeft: Kirigami.Units.gridUnit * 1.4 + nameW + Kirigami.Units.smallSpacing
                        readonly property real trackRight: width - Kirigami.Units.smallSpacing - tailW - Kirigami.Units.smallSpacing
                        readonly property real hoverTime: now - hours * 3600 * (1 - hoverFrac)
                        function clockOf(t) { var d = new Date(t * 1000); return ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2); }
                        function spanOf(row, t) {                         // the span of `row` that covers t, or null
                            var sp = row.spans || [];
                            for (var i = 0; i < sp.length; i++) if (sp[i][0] <= t && (sp[i][1] === null || sp[i][1] === undefined || t <= sp[i][1])) return sp[i];
                            return null;
                        }
                        readonly property var atMoment: {
                            if (hoverFrac < 0) return null;
                            var t = hoverTime, under = [];
                            for (var i = 0; i < (strip.rows || []).length; i++) if (spanOf(strip.rows[i], t)) under.push(strip.rows[i].name);
                            return { t: t, under: under };
                        }
                        // One line. Over a row it is that oblast's story at the moment - the bars already show who else
                        // is under alert; between rows, the moment's count alone.
                        readonly property string readout: {
                            if (!atMoment) return "";
                            var t = clockOf(atMoment.t);
                            var row = hoverRow >= 0 ? (strip.rows || []).slice(0, 14)[hoverRow] : null;
                            if (!row) return t + " \u00b7 " + (atMoment.under.length === 0 ? "no oblast under alert" : atMoment.under.length + " under alert");
                            var sp = spanOf(row, atMoment.t);
                            if (!sp) return t + " \u00b7 " + row.name + ": clear";
                            var on = sp[1] === null || sp[1] === undefined;
                            var mins = Math.round(((on ? now : sp[1]) - sp[0]) / 60);
                            var len = mins >= 60 ? Math.floor(mins / 60) + " h " + (mins % 60) + " min" : mins + " min";
                            return t + " \u00b7 " + row.name + ": alert " + clockOf(sp[0]) + "\u2013" + (on ? "now" : clockOf(sp[1])) + " (" + len + ")";
                        }
                        MouseArea {
                            anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton
                            onPositionChanged: function (m) {
                                var f = (m.x - parent.trackLeft) / Math.max(1, parent.trackRight - parent.trackLeft);
                                parent.hoverFrac = f >= 0 && f <= 1 ? f : -1;
                                var rowH = stripCol.children.length > 1 ? stripCol.children[0].height + stripCol.spacing : 0;    // the rows are alike
                                var i = rowH > 0 ? Math.floor((m.y - stripCol.y) / rowH) : -1;
                                parent.hoverRow = i >= 0 && i < Math.min(14, (parent.strip.rows || []).length) ? i : -1;
                            }
                            onExited: { parent.hoverFrac = -1; parent.hoverRow = -1 }
                        }
                        Rectangle {                                       // the row under the pointer, lightly lit (outside the layout, so it takes no cell)
                            visible: parent.hoverRow >= 0 && stripCol.children.length > 0
                            readonly property real rowH: stripCol.children.length > 0 ? stripCol.children[0].height + stripCol.spacing : 0
                            x: stripCol.x - 2; y: stripCol.y + parent.hoverRow * rowH - 1; width: stripCol.width + 4; height: Math.max(0, rowH - stripCol.spacing + 2); radius: 2
                            color: Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, 0.12)
                        }
                        Rectangle {                                       // the cursor: a thin line at the moment, over every row
                            visible: parent.hoverFrac >= 0
                            x: parent.trackLeft + parent.hoverFrac * (parent.trackRight - parent.trackLeft); y: stripCol.y
                            width: 1; height: axisRow.y
                            color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.55)
                        }
                        ColumnLayout {
                            id: stripCol
                            anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: Kirigami.Units.gridUnit * 1.4; rightMargin: Kirigami.Units.smallSpacing; topMargin: Kirigami.Units.smallSpacing }
                            spacing: 2
                            Repeater {
                                model: (strip.rows || []).slice(0, 14)
                                RowLayout {
                                    id: stripLine
                                    required property var modelData
                                    required property int index
                                    Layout.fillWidth: true
                                    spacing: Kirigami.Units.smallSpacing
                                    PC3.Label {
                                        Layout.preferredWidth: nameW; elide: Text.ElideRight; textFormat: Text.PlainText
                                        text: modelData.name; font.pointSize: root.smallPt
                                        opacity: modelData.active ? 0.95 : 0.6; font.bold: modelData.active && !modelData.long
                                    }
                                    Item {
                                        id: track
                                        Layout.fillWidth: true; implicitHeight: 9
                                        Rectangle { anchors.fill: parent; radius: 2; color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.06) }
                                        Repeater {
                                            model: modelData.spans || []
                                            Rectangle {
                                                required property var modelData
                                                readonly property real t0: Math.max(0, (modelData[0] - (now - hours * 3600)) / (hours * 3600))
                                                readonly property real t1: modelData[1] === null || modelData[1] === undefined ? 1 : Math.min(1, (modelData[1] - (now - hours * 3600)) / (hours * 3600))
                                                readonly property bool on: modelData[1] === null || modelData[1] === undefined
                                                readonly property bool freshNow: on && (now - Math.max(modelData[0], modelData[2] || 0)) < 15 * 60
                                                x: t0 * track.width; width: Math.max(2, (t1 - t0) * track.width); height: parent.height; radius: 2
                                                color: !on ? Qt.rgba(0.78, 0.25, 0.23, 0.45) : stripLine.modelData.long ? "#9a6a2a" : freshNow ? "#ff3b30" : "#c8403a"
                                                Rectangle { visible: freshNow; anchors.fill: parent; radius: 2; color: "transparent"; border.width: 1; border.color: Qt.rgba(1, 0.4, 0.35, 0.9) }
                                            }
                                        }
                                    }
                                    PC3.Label {
                                        Layout.preferredWidth: Kirigami.Units.gridUnit * 2.6; horizontalAlignment: Text.AlignRight
                                        text: modelData.active ? (modelData.on_minutes >= 60 ? Math.round(modelData.on_minutes / 60) + " h" : modelData.on_minutes + " m") : "clear"
                                        font.pointSize: root.smallPt; opacity: modelData.active ? 0.8 : 0.45
                                    }
                                }
                            }
                            RowLayout {                                             // the axis
                                id: axisRow
                                Layout.fillWidth: true
                                spacing: 0
                                Item { Layout.preferredWidth: nameW + Kirigami.Units.smallSpacing }
                                PC3.Label { text: "\u2212" + Math.round(hours) + " h"; font.pointSize: root.smallPt * 0.9; opacity: 0.4 }
                                Item { Layout.fillWidth: true }
                                PC3.Label { text: "\u2212" + Math.round(hours / 2) + " h"; font.pointSize: root.smallPt * 0.9; opacity: 0.4 }
                                Item { Layout.fillWidth: true }
                                PC3.Label { text: "now"; font.pointSize: root.smallPt * 0.9; opacity: 0.4 }
                                Item { Layout.preferredWidth: Kirigami.Units.gridUnit * 2.6 + Kirigami.Units.smallSpacing }
                            }
                            RowLayout {                                             // the legend: four swatches, what the colours mean
                                Layout.fillWidth: true
                                spacing: Kirigami.Units.smallSpacing
                                Repeater {
                                    model: [{ c: "#ff3b30", o: true, t: "raised or renewed in 15 min" }, { c: "#c8403a", o: false, t: "on, raised within " + Math.round(hours) + " h" },
                                            { c: "#9a6a2a", o: false, t: "on for over 6 h" }, { c: Qt.rgba(0.78, 0.25, 0.23, 0.45), o: false, t: "cleared" }]
                                    RowLayout {
                                        required property var modelData
                                        spacing: 3
                                        Rectangle { width: 14; height: 7; radius: 2; color: modelData.c; border.width: modelData.o ? 1 : 0; border.color: Qt.rgba(1, 0.4, 0.35, 0.9) }
                                        PC3.Label { text: modelData.t; font.pointSize: root.smallPt * 0.9; opacity: 0.55 }
                                    }
                                }
                                Item { Layout.fillWidth: true }
                            }
                            PC3.Label {                                             // the readout, or the strip's own summary when the pointer is away
                                Layout.fillWidth: true; Layout.preferredWidth: 1    // (a wrapping label must not widen the column with its full text)
                                readonly property int underNow: (strip.rows || []).filter(function (r) { return r.active }).length
                                readonly property int alerts6h: (strip.rows || []).reduce(function (n, r) { return n + (r.spans || []).length }, 0)
                                text: readout !== "" ? readout
                                      : underNow + " under alert now \u00b7 " + alerts6h + " alert" + (alerts6h === 1 ? "" : "s") + " in " + Math.round(hours) + " h"
                                        + ((strip.rows || []).length > 14 ? " \u00b7 +" + ((strip.rows || []).length - 14) + " more oblasts" : "") + " \u00b7 hover for a moment"
                                opacity: readout !== "" ? 0.9 : 0.5; font.pointSize: root.smallPt; wrapMode: Text.Wrap; textFormat: Text.PlainText
                            }
                        }
                    }
                }
                // A group's header: chevron, the kind, how many, and the one fact that matters
                Component {
                    id: headerRow
                    PC3.ItemDelegate {
                        property var modelData: ({})           // set by the Loader once created
                        readonly property bool open: !!modelData.open
                        onClicked: root.toggleKind(modelData.kind)
                        background: Rectangle { color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.06); radius: 3 }
                        contentItem: RowLayout {
                            spacing: Kirigami.Units.smallSpacing
                            Kirigami.Icon { source: open ? "arrow-down" : "arrow-right"; implicitWidth: Kirigami.Units.iconSizes.small; implicitHeight: implicitWidth; opacity: 0.7 }
                            Kirigami.Icon {                          // wildfires and satellites have an icon of their own (icons/<kind>.svg)
                                visible: root.kindIconUrl(modelData.kind) !== ""
                                source: root.kindIconUrl(modelData.kind); isMask: true; color: Kirigami.Theme.textColor; opacity: 0.85
                                implicitWidth: Kirigami.Units.iconSizes.small; implicitHeight: implicitWidth
                                Layout.preferredWidth: Kirigami.Units.gridUnit * 1.2
                            }
                            PC3.Label { font.pointSize: root.pt; visible: root.kindIconUrl(modelData.kind) === ""; text: root.kindIcon[modelData.kind] || "•"; Layout.preferredWidth: Kirigami.Units.gridUnit * 1.2; horizontalAlignment: Text.AlignHCenter; opacity: 0.8 }
                            PC3.Label { text: root.kindPlural[modelData.kind] || modelData.kind; font.bold: true; font.capitalization: Font.AllUppercase; font.letterSpacing: 0.5; font.pointSize: root.smallPt }
                            PC3.Label { Layout.fillWidth: true; elide: Text.ElideRight; opacity: 0.6; font.pointSize: root.smallPt; horizontalAlignment: Text.AlignRight
                                        readonly property string fact: root.kindFact(modelData.kind, modelData.items || [])
                                        text: modelData.hidden ? "off on the map \u00b7 " + modelData.count + " hidden" : modelData.count + (fact ? " \u00b7 " + fact : "") }
                            PC3.Label {                              // when the source was last read; orange when stale or failing
                                readonly property bool stale: root.kindStale(modelData.kind)
                                text: root.kindStamp(modelData.kind)
                                font.pointSize: root.smallPt
                                color: stale ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.textColor
                                opacity: stale ? 0.95 : 0.45
                                Layout.rightMargin: Kirigami.Units.smallSpacing
                                PC3.ToolTip.text: "Source " + (stale && root.kindProblem(modelData.kind) ? "not answering; last read " : "last read ") + root.kindStamp(modelData.kind); PC3.ToolTip.visible: stampHover.containsMouse
                                MouseArea { id: stampHover; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
                            }
                        }
                    }
                }
                Component {
                    id: eventRow
                    PC3.ItemDelegate {
                        id: row
                        property var modelData: ({})           // set by the Loader once created
                        readonly property bool facilitiesOpen: !!root.openFacilities[modelData.key]
                        readonly property bool fresh: root.isNew(modelData)
                        readonly property bool soon: root.isSoon(modelData)
                        readonly property color accent: soon ? "#ffb347" : modelData.level >= 3 ? Kirigami.Theme.negativeTextColor
                                                      : modelData.level === 2 ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.highlightColor
                        background: Rectangle {
                            // the selected row (clicked) in the highlight colour with a border, over the NEW / SOON tints
                            color: row.highlighted ? Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, 0.28)
                                 : soon ? Qt.rgba(1, 0.7, 0.28, 0.16) : fresh ? Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, 0.12) : "transparent"
                            // the row under the pointer gets a soft tint in the theme's highlight colour, as Plasma's own lists do (a
                            // wide list has blank space, and the pointer's row is otherwise hard to tell); the selected row a border
                            border.width: row.highlighted ? 1 : 0; border.color: Kirigami.Theme.highlightColor
                            radius: 3
                            Rectangle { anchors.fill: parent; radius: 3; visible: row.hovered && !row.highlighted
                                        color: Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, 0.10) }
                            Rectangle {                           // accent bar: new or imminent items get their colour on the left edge
                                visible: fresh || soon
                                anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
                                width: 3; radius: 1
                                color: accent
                            }
                        }
                        // a click selects the row (highlighted) and opens its bubble at once; a second click on the selected
                        // row opens the link; scrolling the list drops the selection
                        highlighted: root.selectedKey !== "" && root.selectedKey === modelData.key
                        onClicked: {
                            if (highlighted) { root.openWeb(modelData.url); return; }
                            root.selectedKey = modelData.key || "";
                            if (root.previewMode > 0) root.bubbleNow(row, modelData);
                        }
                        // a plain tooltip with the link when previews are off; otherwise the preview bubble, after a short hover
                        PC3.ToolTip.text: (modelData.url ? "Click to select; click again to open: " + modelData.url : "No link") + (modelData.lat !== null && modelData.lat !== undefined ? "\n" + Number(modelData.lat).toFixed(2) + ", " + Number(modelData.lon).toFixed(2) : "")
                        PC3.ToolTip.visible: hovered && root.previewMode === 0
                        onHoveredChanged: {
                            if (hovered && root.previewMode > 0) root.bubbleFor(row, modelData);
                            else if (!hovered) root.bubbleAway(row);
                            if (hovered) root.focusOn(modelData); else root.focusOff(modelData);
                        }
                        contentItem: RowLayout {
                            spacing: Kirigami.Units.smallSpacing
                            Kirigami.Icon {
                                visible: !root.grouped && root.kindIconUrl(modelData.kind) !== ""   // in groups the header carries the kind's icon
                                source: root.kindIconUrl(modelData.kind); isMask: true
                                color: modelData.level >= 3 ? Kirigami.Theme.negativeTextColor : modelData.level === 2 ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.textColor
                                implicitWidth: Kirigami.Units.iconSizes.smallMedium; implicitHeight: implicitWidth
                                Layout.preferredWidth: Kirigami.Units.gridUnit * 1.4
                            }
                            PC3.Label {
                                visible: !root.grouped && root.kindIconUrl(modelData.kind) === ""
                                text: root.kindIcon[modelData.kind] || "•"
                                font.pointSize: root.pt * 1.3
                                color: modelData.level >= 3 ? Kirigami.Theme.negativeTextColor : modelData.level === 2 ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.textColor
                                Layout.preferredWidth: Kirigami.Units.gridUnit * 1.4
                                horizontalAlignment: Text.AlignHCenter
                            }
                            Rectangle {                              // in groups: a small severity dot instead of the icon
                                visible: root.grouped
                                Layout.preferredWidth: 7; Layout.preferredHeight: 7; radius: 4
                                Layout.leftMargin: Kirigami.Units.smallSpacing
                                color: modelData.level >= 3 ? Kirigami.Theme.negativeTextColor : modelData.level === 2 ? Kirigami.Theme.neutralTextColor : Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.35)
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Kirigami.Units.smallSpacing
                                    PC3.Label { font.pointSize: root.pt; Layout.fillWidth: true; text: modelData.title; textFormat: Text.PlainText; elide: Text.ElideRight; font.bold: fresh || soon }
                                    Rectangle {                   // "NEW" / "SOON" / "LIVE" tag
                                        visible: fresh || soon || !!modelData.webcast_live
                                        radius: 3; implicitHeight: tag.implicitHeight + 2; implicitWidth: tag.implicitWidth + 8
                                        color: modelData.webcast_live ? "#e53935" : accent
                                        PC3.Label { id: tag; anchors.centerIn: parent; text: modelData.webcast_live ? "LIVE" : soon ? "SOON" : "NEW"; font.pointSize: root.smallPt; font.bold: true; color: "white" }
                                    }
                                }
                                PC3.Label {
                                    Layout.fillWidth: true; elide: Text.ElideRight; opacity: 0.7; textFormat: Text.PlainText
                                    font.pointSize: root.smallPt
                                    text: (root.grouped ? "" : (root.kindName[modelData.kind] || "") + " \u00b7 ") + (modelData.pin ? modelData.detail
                                          : (modelData.nonew ? "" : (root.range > 0 ? Qt.formatDateTime(new Date(modelData.when * 1000), "d MMM hh:mm") + " (" + root.ago(modelData.when) + ")" : root.ago(modelData.when)) + " \u00b7 ") + modelData.detail)
                                }
                                // a storm's oil and gas facilities: a chip for what it crossed, one for what lies in its
                                // path; a click on a chip unfolds the full list under the storm, another folds it back
                                Flow {
                                    Layout.fillWidth: true
                                    Layout.topMargin: 2
                                    spacing: Kirigami.Units.smallSpacing
                                    visible: root.facilityChips(modelData.facilities).length > 0
                                    Repeater {
                                        model: root.facilityChips(modelData.facilities)
                                        Rectangle {
                                            required property var modelData
                                            radius: height / 2
                                            implicitHeight: chip.implicitHeight + 4; implicitWidth: chip.implicitWidth + 14
                                            color: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, chipHover.containsMouse ? 0.16 : 0.08)
                                            border.width: 1; border.color: modelData.crossed ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.neutralTextColor
                                            PC3.Label { id: chip; anchors.centerIn: parent; text: modelData.text; font.pointSize: root.smallPt; textFormat: Text.PlainText }
                                            PC3.ToolTip.text: facilitiesOpen ? "Fold the list away" : "Unfold the full list"; PC3.ToolTip.visible: !!(chipHover && chipHover.containsMouse)
                                            HoverHandler { id: chipHover }
                                            TapHandler { onTapped: root.toggleFacilities(row.modelData.key) }
                                        }
                                    }
                                }
                                Repeater {                            // the unfolded list: a heading per group, then each facility
                                    model: facilitiesOpen ? root.facilityRows(modelData.facilities) : []
                                    RowLayout {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        Layout.leftMargin: Kirigami.Units.gridUnit * 0.6
                                        spacing: Kirigami.Units.smallSpacing
                                        PC3.Label {
                                            text: modelData.head ? (modelData.crossed ? "\u2713" : "\u2192") : (modelData.kind === "refinery" ? "\u25b2" : "\u25a0")
                                            opacity: modelData.head ? 0.8 : 0.55
                                            font.pointSize: root.smallPt
                                            Layout.preferredWidth: Kirigami.Units.gridUnit * 0.9
                                            horizontalAlignment: Text.AlignHCenter
                                        }
                                        PC3.Label {
                                            Layout.fillWidth: true; elide: Text.ElideRight; textFormat: Text.PlainText
                                            text: modelData.text
                                            opacity: modelData.head ? 0.8 : 0.65
                                            font.pointSize: root.smallPt
                                            font.italic: modelData.head
                                        }
                                    }
                                }
                            }
                            Repeater {                                // extra links an item carries (e.g. who is aboard the ISS)
                                model: modelData.links || []
                                PC3.ToolButton {
                                    required property var modelData
                                    icon.name: modelData.icon || "internet-web-browser"
                                    display: PC3.AbstractButton.IconOnly
                                    Accessible.name: modelData.name || modelData.title || "Open"
                                    PC3.ToolTip.text: modelData.label + "\n" + modelData.url; PC3.ToolTip.visible: hovered
                                    onClicked: root.openWeb(modelData.url)
                                }
                            }
                            Kirigami.Icon { source: "internet-web-browser"; visible: !!modelData.url; implicitWidth: Kirigami.Units.iconSizes.small; implicitHeight: implicitWidth; opacity: 0.6 }
                        }
                    }
                }
            }

            // ---- Live ---------------------------------------------------------------
            ColumnLayout {
                id: liveTab
                visible: tabs.currentIndex === 1
                Layout.fillWidth: true; Layout.fillHeight: true
                spacing: Kirigami.Units.smallSpacing
                // a saved copy of an earlier default (NASA's old broadcast awQzjn72bI0, or its October 2026 one with the playlist, which
                // was the default for two days) is read as today's default, Sen's 4K view; the NASA stream stays in the list below
                readonly property string savedUrl: Plasmoid.configuration.LiveUrl || ""
                readonly property bool savedIsOldDefault: savedUrl.indexOf("awQzjn72bI0") >= 0 || (savedUrl.indexOf("ROboUHfPUrU") >= 0 && savedUrl.indexOf("list=PL2aBZuCeDwlQMf6xMgQAUAY_nbHAgW5jz") >= 0)
                readonly property string liveUrl: savedIsOldDefault ? "https://www.youtube.com/@sen/live" : savedUrl
                readonly property string nasaHd: "https://www.youtube.com/watch?v=ROboUHfPUrU&list=PL2aBZuCeDwlQMf6xMgQAUAY_nbHAgW5jz"
                function idOf(u) {
                    var m = u.match(/[?&]v=([\w-]{6,})/) || u.match(/youtu\.be\/([\w-]{6,})/) || u.match(/\/live\/([\w-]{6,})/);
                    return m ? m[1] : "";
                }
                // a channel's /live page (youtube.com/@NASA/live) names no video: the page is read once and its canonical
                // watch link gives the stream that is on now, so these embed like a fixed id
                property var resolved: ({})
                property string resolving: ""
                readonly property bool channelLive: /youtube\.com\/(@[\w.-]+|channel\/[\w-]+|c\/[\w-]+|user\/[\w-]+)\/live\/?(\?.*)?$/.test(chosenUrl)
                function resolve(u, fresh) {
                    if (!channelLive || resolving === u) return;
                    // an earlier empty answer is not final: the next time this stream is chosen it is asked again, fresh, once
                    if (resolved[u] !== undefined && !fresh) { if (resolved[u] === "" && !retried[u]) { retried[u] = true; fresh = true; } else return; }
                    // "resolving" is set only once the helper has really been asked: chosenUrl changes while this layout is still
                    // being built, before liveExec exists, and a throw after setting it left the tab "Looking for the stream" for good
                    try {
                        liveExec.connectSource(root.helperShell + "live-url '" + u.replace(/'/g, "") + "'" + (fresh ? " --fresh" : "") + " # " + Date.now());
                        resolving = u;
                        resolveWatch.restart();
                    } catch (e) {
                        console.warn("livemap widget: live-url could not be asked yet:", e);
                    }
                }
                // no answer within 40 s (two page fetches at most): give up on this ask so Reload comes back
                Timer { id: resolveWatch; interval: 40000; onTriggered: { if (liveTab.resolving !== "") { liveTab.resolveNote = "The helper did not answer in time"; liveTab.resolving = ""; } } }
                Component.onCompleted: { root.liveTabItem = liveTab; resolve(chosenUrl); streamWrite(); }   // a fresh widget: a stream an earlier one left on the desktop is off
                property string resolveNote: ""
                property var retried: ({})
                Timer { id: retryTimer; property string url: ""; interval: 4000; onTriggered: if (liveTab.chosenUrl === url) liveTab.resolve(url, true) }
                // The desktop player: the settings page's command when the user changed it; otherwise whichever of mpv
                // and VLC is installed (asked once, when the tab is first shown), and no button when neither is
                readonly property string defaultPlayer: "mpv --ytdl --force-window=immediate --ontop --geometry=640x360-20-60 --title=\"ISS live\""
                readonly property bool customPlayer: !!Plasmoid.configuration.LivePlayer && Plasmoid.configuration.LivePlayer !== defaultPlayer
                property var players: []                   // ["mpv", "vlc"], those found on the PATH
                property bool playersAsked: false
                // the players as installed by the distribution, or as Flatpaks (io.mpv.Mpv, org.videolan.VLC), which are not on the PATH
                readonly property string mpvArgs: " --ytdl --force-window=immediate --ontop --geometry=640x360-20-60 --title=\"ISS live\""
                readonly property string playerCommand: customPlayer ? Plasmoid.configuration.LivePlayer
                                                      : players.indexOf("mpv") >= 0 ? defaultPlayer : players.indexOf("flatpak:mpv") >= 0 ? "flatpak run io.mpv.Mpv" + mpvArgs
                                                      : players.indexOf("vlc") >= 0 ? "vlc --one-instance" : players.indexOf("flatpak:vlc") >= 0 ? "flatpak run org.videolan.VLC --one-instance" : ""
                readonly property string playerName: customPlayer ? String(Plasmoid.configuration.LivePlayer).trim().split(/\s+/)[0].replace(/^.*\//, "")
                                                   : players.indexOf("mpv") >= 0 || players.indexOf("flatpak:mpv") >= 0 ? "mpv" : players.indexOf("vlc") >= 0 || players.indexOf("flatpak:vlc") >= 0 ? "VLC" : ""
                Exec {
                    id: playerProbe
                    onNewData: function (source, data) { disconnectSource(source); liveTab.players = String(data.stdout || "").trim().split("\n").filter(function (x) { return x !== ""; }); }
                }
                Exec {
                    id: liveExec
                    onNewData: function (source, data) {
                        disconnectSource(source);
                        var r = {}; for (var k in liveTab.resolved) r[k] = liveTab.resolved[k];
                        try {
                            var a = JSON.parse(data.stdout);
                            console.warn("livemap widget: live-url answered", data.stdout.trim().substring(0, 200), "exit", data["exit code"]);
                            r[a.url] = a.video || "";                       // "" = asked, nothing on now
                            liveTab.resolveNote = a.error ? "YouTube could not be asked: " + a.error : (!a.video ? "The helper looked (" + (a.how || "?") + (a.cached ? ", from its cache" : "") + ")." : "");
                            // an empty first answer is asked again once, fresh, a few seconds later: YouTube's first reply to
                            // a new session sometimes names nothing (this used to need a Reload after every install)
                            if (!a.video && !a.cached && !liveTab.retried[a.url]) { liveTab.retried[a.url] = true; retryTimer.url = a.url; retryTimer.restart(); }
                        } catch (e) {
                            console.warn("livemap widget: live-url gave no JSON -", String(data.stderr || data.stdout).trim().substring(0, 300), "exit", data["exit code"]);
                            liveTab.resolveNote = "The helper did not answer: " + String(data.stderr || data.stdout).trim().split("\n").pop();
                        }
                        liveTab.resolved = r; liveTab.resolving = "";
                    }
                }
                onChosenUrlChanged: resolve(chosenUrl)
                onVisibleChanged: {
                    if (visible) resolve(chosenUrl);
                    if (visible && !playersAsked) { playersAsked = true; playerProbe.connectSource("for p in mpv vlc; do command -v $p >/dev/null 2>&1 && echo $p; done; if command -v flatpak >/dev/null 2>&1; then flatpak info io.mpv.Mpv >/dev/null 2>&1 && echo flatpak:mpv; flatpak info org.videolan.VLC >/dev/null 2>&1 && echo flatpak:vlc; fi # players"); }
                }
                readonly property string videoId: idOf(chosenUrl) || (channelLive ? (resolved[chosenUrl] || "") : "")
                readonly property string playlist: (function () { var m = chosenUrl.match(/[?&]list=([\w-]{10,})/); return m ? m[1] : ""; })()
                property bool playHere: false              // "Play here" on the placeholder: embed for this popup session
                readonly property bool embed: (Plasmoid.configuration.LiveEmbed || playHere) && root.inFront && visible
                property int chosen: 0                     // 0 = the ISS stream from the settings; then the launches with a webcast
                readonly property var extra: String(Plasmoid.configuration.LiveExtra || "").split("\n").map(function (line) {
                    var i = line.indexOf("|");
                    return i > 0 ? { title: line.substring(0, i).trim(), url: line.substring(i + 1).trim() } : { title: line.trim(), url: line.trim() };
                }).filter(function (c) { return c.url.indexOf("http") === 0; })
                readonly property var choices: (function () {
                    var first = { title: liveUrl.indexOf("@sen") >= 0 ? "Sen 4K Earth views (Columbus module)" : "ISS live view", url: liveUrl };
                    var list = [first].concat(root.webcasts.map(function (L) {
                        return { title: (L.webcast_live ? "LIVE · " : "") + L.title + " · " + root.ago(L.when), url: L.videos[0].url };
                    }));
                    // the saved extras, without a second copy of the first stream; a saved list from before the change gains NASA's HD stream
                    var seen = {}; seen[first.url] = true;
                    var more = extra.filter(function (c) { if (seen[c.url] || (first.url.indexOf("@sen") >= 0 && c.url.indexOf("@sen") >= 0)) return false; seen[c.url] = true; return true; });
                    if (savedIsOldDefault && !more.some(function (c) { return c.url.indexOf("ROboUHfPUrU") >= 0; })) more.unshift({ title: "NASA HD Earth views (Harmony camera)", url: nasaHd });
                    return list.concat(more);
                })()
                readonly property string chosenUrl: (choices[Math.min(chosen, choices.length - 1)] || {}).url || ""
                // ---- what each stream is: camera, delay, what to expect - a ? beside the list, like the Sky tab's ----
                readonly property var streamNotes: [
                    { match: "@sen", title: "Sen · 4K Earth views", lines: [
                        "Sen's SpaceTV-1: three 4K cameras on the outside of ESA's Columbus module (flown in 2024). One looks forward along the direction of travel to the horizon, one straight down, one at Harmony's forward docking port; the stream cuts between them.",
                        "Delay: the picture reaches you some 20 to 60 seconds after the camera saw it - the station's downlink, Sen's processing and YouTube's buffering. At 7.7 km/s that is 150 to 450 km behind the marker on the map, which shows where the station is now. Read the TIME UTC box in the overlay against your clock for the exact figure.",
                        "The forward camera shows ground hundreds of kilometres ahead of the station, so a coastline in the picture is not under the marker either.",
                        "Gaps: for a few minutes each orbit the station is out of relay-satellite coverage and the stream shows a notice or a recent replay; the overlay says so."] },
                    { match: "ROboUHfPUrU", title: "NASA · HD Earth views", lines: [
                        "NASA's external high-definition camera view, mostly the Earth below; the broadcast id changes now and then, so the list carries NASA's playlist, which follows it.",
                        "Delay: typically 30 to 60 seconds behind real time. When the station is out of relay coverage the picture goes grey or blue; during crew operations the view may switch to the cabin."] },
                    { match: "M3HKLzjvKPc", title: "NASA · ISS inside and out", lines: [
                        "The same NASA feed with the crew's working day: cabin views and air-to-ground audio when the crew is on duty (roughly 06:00 to 19:30 UTC), Earth views otherwise. Delay 30 to 60 seconds."] },
                    { match: "@NASA/live", title: "NASA TV", lines: [
                        "NASA's programme channel: launches, spacewalks, dockings and briefings as scheduled, not a continuous Earth view. Between events it shows replays or the Earth feed."] },
                    { match: "@CGTN", title: "CGTN · Tiangong events", lines: [
                        "China's state broadcaster's English channel. Tiangong launches, dockings and spacewalks are carried live here; the rest of the time it is a news channel. Tiangong's own orbit is drawn on the map from CelesTrak elements; there is no continuous public camera feed from the station."] } ]
                function notesFor(url) {
                    var u = String(url || "");
                    for (var i = 0; i < streamNotes.length; i++) if (u.indexOf(streamNotes[i].match) >= 0) return streamNotes[i];
                    return { title: "About this stream", lines: ["A YouTube live stream chosen in the widget's settings. Live video reaches you some 20 to 60 seconds after the camera saw it, so a view from orbit always trails the marker on the map, which shows where the spacecraft is now."] };
                }
                property bool infoOpen: false
                Item { id: streamInfoAnchor; parent: streamInfo; height: parent.height; opacity: 0 }
                function placeInfo() {
                    streamInfoAnchor.x = liveTab.mapToItem(streamInfo, 0, 0).x; streamInfoAnchor.width = liveTab.width;
                    var win = liveTab.Window.window, mine = liveTab.mapToItem(null, liveTab.width / 2, 0).x;
                    streamInfoDialog.location = win && mine > win.width / 2 ? PlasmaCore.Types.RightEdge : PlasmaCore.Types.LeftEdge;
                    streamInfoDialog.visualParent = null; streamInfoDialog.visualParent = streamInfoAnchor;
                }
                property bool infoPinned: false
                property bool infoHovered: false
                // The stream on the desktop: the wallpaper reads stream.ini (StreamLayer.qml) and plays the stream
                // full-bleed while the file says on and its stamp is fresh; the widget's own player unloads meanwhile
                // (one stream, one decoder). Stamped every ten minutes while on; off after twelve hours, on the widget's
                // own start, and when the stream chosen here changes; twelve hours at most. Never saved in the settings (fit/fill is).
                property bool onDesktopStream: false
                onOnDesktopStreamChanged: root.streamOnDesktop = onDesktopStream
                property real onDesktopSince: 0
                readonly property url streamUrl: StandardPaths.writableLocation(StandardPaths.GenericDataLocation) + "/livemap/stream.ini"
                function setDesktopStream(on) {
                    onDesktopStream = on && videoId !== "";
                    if (onDesktopStream) onDesktopSince = Date.now();
                    streamWrite();
                }
                function streamWrite() {
                    var doc = onDesktopStream ? { on: true, videoId: videoId, playlist: playlist, fill: !!Plasmoid.configuration.LiveFill, title: (choices[Math.min(chosen, choices.length - 1)] || {}).title || "", at: Math.round(Date.now() / 1000) }
                                              : { on: false, at: Math.round(Date.now() / 1000) };
                    if (streamStoreComp.status !== Component.Ready) { console.warn("livemap widget: QtCore.Settings not available, the stream cannot reach the desktop"); onDesktopStream = false; return; }
                    var s = streamStoreComp.createObject(liveTab, { location: streamUrl });
                    if (s) { s.stream = JSON.stringify(doc).replace(/['\\]/g, ""); if (typeof s.sync === "function") s.sync(); s.destroy(); }
                }
                Component { id: streamStoreComp; StreamStore {} }
                Timer { interval: 10 * 60 * 1000; running: liveTab.onDesktopStream; repeat: true
                        onTriggered: { if (Date.now() - liveTab.onDesktopSince > 12 * 3600 * 1000) liveTab.setDesktopStream(false); else liveTab.streamWrite(); } }
                onVideoIdChanged: if (onDesktopStream) setDesktopStream(false)
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    FitCombo {
                        Layout.fillWidth: true
                        model: liveTab.choices.map(function (c) { return c.title })
                        currentIndex: Math.min(liveTab.chosen, liveTab.choices.length - 1)
                        onActivated: function (i) { liveTab.chosen = i }
                    }
                    PC3.ToolButton {
                        visible: liveWeb.status === Loader.Ready || (liveTab.channelLive && liveTab.videoId === "" && liveTab.resolving === "")
                        icon.name: "view-refresh"; Accessible.name: "Reload the stream"
                        PC3.ToolTip.text: liveTab.channelLive ? "Reload: look again for the stream that is on now" : "Reload the stream"; PC3.ToolTip.visible: hovered
                        onClicked: { if (liveTab.channelLive) liveTab.resolve(liveTab.chosenUrl, true); if (liveWeb.item) liveWeb.item.show() }
                    }
                    PC3.ToolButton {
                        id: toDesktop
                        visible: liveTab.videoId !== "" && liveWeb.status !== Loader.Error && Plasmoid.configuration.LiveEmbed
                        icon.name: liveTab.onDesktopStream ? "view-restore" : "view-fullscreen"
                        Accessible.name: liveTab.onDesktopStream ? "Back to the widget" : "Put on the desktop"
                        PC3.ToolTip.text: liveTab.onDesktopStream ? "Back to the widget: take the stream off the desktop" : "Put on the desktop: the stream fills the wallpaper (muted) until taken off"
                        PC3.ToolTip.visible: hovered
                        onClicked: liveTab.setDesktopStream(!liveTab.onDesktopStream)
                    }
                    PC3.ToolButton {
                        visible: liveTab.onDesktopStream
                        icon.name: Plasmoid.configuration.LiveFill ? "zoom-fit-best" : "zoom-fit-width"
                        Accessible.name: Plasmoid.configuration.LiveFill ? "Fit: the whole picture, letterboxed" : "Fill: the picture covers the screen"
                        PC3.ToolTip.text: Plasmoid.configuration.LiveFill ? "Fit: show the whole picture, with bars at the sides on a wide screen" : "Fill: cover the screen, cropping the picture's top and bottom on a wide screen"
                        PC3.ToolTip.visible: hovered
                        onClicked: { Plasmoid.configuration.LiveFill = !Plasmoid.configuration.LiveFill; liveTab.streamWrite(); }
                    }
                    PC3.ToolButton {
                        id: streamInfo
                        icon.name: "help-contextual"
                        Accessible.name: "About this stream"
                        opacity: liveTab.infoOpen ? 1 : 0.6
                        hoverEnabled: true
                        PC3.ToolTip.text: "About this stream"; PC3.ToolTip.visible: hovered && !liveTab.infoOpen
                        Timer { id: streamInfoOpen; interval: 350; onTriggered: if (streamInfo.hovered) liveTab.infoOpen = true }
                        Timer { id: streamInfoClose; interval: 400; onTriggered: if (!liveTab.infoPinned && !streamInfo.hovered && !liveTab.infoHovered) liveTab.infoOpen = false }
                        onHoveredChanged: { if (hovered) { streamInfoClose.stop(); streamInfoOpen.restart(); } else streamInfoClose.restart(); }
                        onClicked: { liveTab.infoPinned = !liveTab.infoPinned; liveTab.infoOpen = liveTab.infoPinned; }
                    }
                }
                onInfoHoveredChanged: if (!infoHovered) streamInfoClose.restart()
                onChosenChanged: { infoPinned = false; infoOpen = false; }
                PlasmaCore.Dialog {
                    id: streamInfoDialog
                    type: PlasmaCore.Dialog.Tooltip
                    // beside the widget, on the side away from the screen edge (the ? sits at the widget's right edge, and
                    // a notes window placed to its right ran off a wide widget's screen): the visual parent is an anchor as
                    // wide as the tab, and the side is read from the widget's place on the screen - as the Events bubble
                    location: PlasmaCore.Types.LeftEdge
                    backgroundHints: PlasmaCore.Dialog.SolidBackground
                    hideOnWindowDeactivate: false
                    visible: liveTab.infoOpen && liveTab.visible && root.inFront
                    visualParent: streamInfoAnchor
                    onVisibleChanged: if (visible) liveTab.placeInfo()
                    mainItem: ColumnLayout {
                        id: streamInfoColumn
                        width: Kirigami.Units.gridUnit * 24
                        height: implicitHeight
                        spacing: Kirigami.Units.smallSpacing
                        readonly property var info: liveTab.notesFor(liveTab.chosenUrl)
                        HoverHandler { onHoveredChanged: liveTab.infoHovered = hovered }
                        PC3.Label { font.pointSize: root.pt; text: streamInfoColumn.info.title; font.bold: true }
                        Repeater {
                            model: streamInfoColumn.info.lines
                            PC3.Label { required property string modelData; Layout.fillWidth: true; wrapMode: Text.Wrap; text: modelData; font.pointSize: root.smallPt; opacity: 0.85 }
                        }
                        PC3.Label { Layout.fillWidth: true; wrapMode: Text.Wrap; opacity: 0.6; font.pointSize: root.smallPt
                                    text: (liveTab.chosenUrl ? liveTab.chosenUrl.replace(/^https?:\/\//, "") : "") + (root.webcasts.length === 0 ? "\nNo launch webcasts listed yet: they appear in the list a day or so before lift-off." : "") }
                        PC3.Label {
                            Layout.fillWidth: true; font.pointSize: root.smallPt; textFormat: Text.RichText
                            text: "Who is aboard: <a href=\"https://issinfo.net/whos-in-space\">issinfo.net</a> - everyone in space right now, by station"
                            onLinkActivated: function (link) { root.openWeb(link) }
                            HoverHandler { cursorShape: Qt.PointingHandCursor }
                        }
                        // the desktop player, for whoever has one set up (the settings page names it; mpv needs yt-dlp for YouTube)
                        PC3.Button {
                            Layout.topMargin: Kirigami.Units.smallSpacing
                            visible: liveTab.playerCommand !== ""
                            icon.name: "media-playback-start"; text: "Open in " + liveTab.playerName
                            enabled: root.webUrl(liveTab.chosenUrl) !== ""
                            onClicked: { exec.connectSource(liveTab.playerCommand + " '" + root.webUrl(liveTab.chosenUrl) + "' >/dev/null 2>&1 & # " + Date.now()); liveTab.infoPinned = false; liveTab.infoOpen = false; }
                            PC3.ToolTip.text: "Runs: " + liveTab.playerCommand + " <url>  (mpv needs yt-dlp for YouTube; another command can be set on the widget's settings page)"
                            PC3.ToolTip.visible: hovered
                        }
                        PC3.Label { visible: liveTab.playerCommand === "" && liveTab.playersAsked; Layout.fillWidth: true; wrapMode: Text.Wrap; opacity: 0.6; font.pointSize: root.smallPt
                                    text: "No desktop player found (mpv or VLC, as a package or a Flatpak); one can be named on the widget's settings page." }
                    }
                }
                Loader {
                    id: liveWeb
                    Layout.fillWidth: true; Layout.fillHeight: true
                    active: liveTab.embed && liveTab.videoId !== "" && !liveTab.onDesktopStream
                    source: "LiveWeb.qml"
                    onLoaded: { item.controls = Qt.binding(function () { return Plasmoid.configuration.LiveControls }); item.playlist = Qt.binding(function () { return liveTab.playlist }); item.videoId = Qt.binding(function () { return liveTab.videoId }) }
                }
                PlasmaExtras.PlaceholderMessage {
                    visible: !liveWeb.active || liveWeb.status === Loader.Error
                    Layout.fillWidth: true; Layout.fillHeight: true
                    iconName: liveTab.onDesktopStream ? "video-display" : "camera-video"
                    text: liveTab.onDesktopStream ? "Playing on the desktop"
                        : liveWeb.status === Loader.Error ? "Embedded player unavailable"
                        : liveTab.channelLive && liveTab.videoId === "" ? (liveTab.resolving !== "" ? "Looking for the stream that is on now…" : "Nothing live on that channel right now")
                        : liveTab.chosenUrl !== "" && liveTab.videoId === "" ? "Not a YouTube stream" : Plasmoid.configuration.LiveEmbed ? (root.onDesktop ? "Player not started" : "Player starts when the popup is open") : "Stream not embedded"
                    explanation: liveTab.onDesktopStream ? "The stream fills the wallpaper, muted. It comes off with the button above, when the widget restarts, or after twelve hours."
                               : liveWeb.status === Loader.Error ? "QtWebEngine's QML module is not installed (qt6-qtwebengine). Use a player below."
                               : liveTab.channelLive && liveTab.videoId === "" ? (liveTab.resolving !== "" ? "" : (liveTab.resolveNote !== "" ? liveTab.resolveNote + " " : "The channel's /live page named no broadcast. ") + "Open it in the browser, or try again later.")
                               : liveTab.chosenUrl !== "" && liveTab.videoId === "" ? "Only YouTube streams can be embedded; use a player or the browser for this one."
                               : Plasmoid.configuration.LiveEmbed ? "" : "Play it here (a browser engine runs inside the widget while the popup is open), in a player, or in the browser."
                    helpfulAction: Kirigami.Action {
                        visible: liveWeb.status !== Loader.Error && liveTab.videoId !== ""
                        enabled: visible
                        text: liveTab.onDesktopStream ? "Back to the widget" : "Play here"; icon.name: liveTab.onDesktopStream ? "view-restore" : "media-playback-start"
                        onTriggered: { if (liveTab.onDesktopStream) liveTab.setDesktopStream(false); else liveTab.playHere = true }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    // the same switch as the settings page's "Player controls": off, the stream is a plain picture that the
                    // pointer never reaches, so YouTube's hover overlays stay away; on, the player's bar and its buttons
                    PC3.CheckBox {
                        visible: liveWeb.status === Loader.Ready
                        text: "Player controls"
                        checked: Plasmoid.configuration.LiveControls
                        onToggled: Plasmoid.configuration.LiveControls = checked
                        PC3.ToolTip.text: checked ? "The player's own bar and buttons are shown; YouTube's title and share overlays appear when the pointer is over the stream"
                                                  : "A plain picture: the pointer never reaches the player, so nothing pops up over the stream"
                        PC3.ToolTip.visible: hovered
                    }
                    // the stream's address, in the same row (the "no launch webcasts yet" note is in the ? notes now)
                    PC3.Label { Layout.fillWidth: true; Layout.leftMargin: Kirigami.Units.largeSpacing; elide: Text.ElideMiddle; opacity: 0.6; font.pointSize: root.smallPt
                                text: liveTab.chosenUrl.replace(/^https?:\/\//, "") }
                    PC3.ToolButton {
                        icon.name: "internet-web-browser"; text: "Open in browser"; display: PC3.AbstractButton.TextBesideIcon
                        enabled: root.webUrl(liveTab.chosenUrl) !== ""; onClicked: root.openWeb(liveTab.chosenUrl)
                    }
                }
            }

            // ---- Sky: the weather, sun, moon and tonight's sky at the home place (SkyTab.qml) ----
            SkyTab {
                id: skyTab
                visible: tabs.currentIndex === 2
                pt: root.pt; smallPt: root.smallPt
                active: visible && root.inFront
                helperShell: root.helperShell
                Layout.fillWidth: true; Layout.fillHeight: true
                // a nested layout can only grow to the sum of its rows' maximums, and a column with height it can give
                // to nobody centres what it has - which pushed the tab bar down, more the taller the widget; so this tab
                // may take any height (and any width), and never asks for more than the frame has
                Layout.minimumHeight: 0
                Layout.maximumHeight: 1e9; Layout.maximumWidth: 1e9
                clip: true
            }

            // ---- Map controls: quick settings on top of the wallpaper's own (mode.json, read within 20 s) ----
            PC3.ScrollView {
                id: mapScroll
                visible: tabs.currentIndex === 3
                Layout.fillWidth: true; Layout.fillHeight: true
                contentWidth: availableWidth
                QQC2.ScrollBar.horizontal.policy: QQC2.ScrollBar.AlwaysOff
                onVisibleChanged: if (visible && root.checks.length === 0) root.checkStatus()   // the chips' health dots
            ColumnLayout {
                id: mapControls
                width: mapScroll.availableWidth
                spacing: Kirigami.Units.smallSpacing

                // what the wallpaper is holding back right now, and why - this used to be a line in the map's corner
                Kirigami.InlineMessage {
                    Layout.fillWidth: true
                    visible: root.saving > 0
                    type: Kirigami.MessageType.Information
                    text: root.savingText + (root.savingWhy.indexOf("load guard") === 0 ? "  \u2014  Full speed below overrides it for a while; Settings > Performance and power sets the thresholds." : "")
                }
                // what keeps the map animating: every tick of the pulse clock redraws the whole screen, so when plasmashell is
                // busy this line says which layer is asking for it
                PC3.Label {
                    Layout.fillWidth: true; wrapMode: Text.Wrap; opacity: 0.7; font.pointSize: root.smallPt
                    text: root.pulsing.length > 0 ? "Map animating at " + root.mapFps + " fps for: " + root.pulsing.map(function (l) { var c = root.layerChips.find(function (x) { return x.layer === l; }); return c ? c.name.toLowerCase() : l; }).join(", ") + " (Settings > Ageing and pulses sets how long events pulse)"
                                                  : "Map still: nothing is pulsing, it redraws only when something changes"
                }
                Heading { text: "Quick settings" }
                // the wallpaper's own cloud switch and opacity, read back from it and written through (widget --set)
                RowLayout {
                    Layout.fillWidth: true
                    readonly property bool cloudsOn: root.pending.ShowClouds !== undefined ? root.pending.ShowClouds : root.layers === null || root.layers.indexOf("clouds") >= 0
                    PC3.Switch {
                        text: "Clouds"
                        checked: parent.cloudsOn
                        onToggled: root.setWallpaper("ShowClouds", checked)
                        PC3.ToolTip.text: "The wallpaper's own Clouds switch"; PC3.ToolTip.visible: hovered
                    }
                    Item { Layout.fillWidth: true }
                    PC3.Slider {
                        id: cloudOpacity
                        enabled: parent.cloudsOn
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 7
                        from: 0; to: 100; stepSize: 5
                        // the state drives the slider only while the pointer is off it, or a report mid-drag yanks it back
                        Binding on value { when: !cloudOpacity.pressed; value: root.pending.CloudOpacity !== undefined ? root.pending.CloudOpacity : root.cloudLevel >= 0 ? root.cloudLevel : 30 }
                        // the number is taken as it is moved (reading it later could return a value the binding had put back),
                        // sent 400 ms after the last move or the moment the pointer lets go
                        onMoved: { cloudSend.asked = Math.round(value); cloudSend.restart(); }
                        onPressedChanged: if (!pressed && cloudSend.running) { cloudSend.stop(); cloudSend.triggered(); }
                        Timer { id: cloudSend; property int asked: -1; interval: 400; onTriggered: if (asked >= 0) root.setWallpaper("CloudOpacity", asked) }
                        PC3.ToolTip.text: "Cloud opacity - the wallpaper's own setting"; PC3.ToolTip.visible: hovered
                    }
                    PC3.Label { font.pointSize: root.pt; text: Math.round(cloudOpacity.value) + " %"; Layout.preferredWidth: Kirigami.Units.gridUnit * 2.5; enabled: parent.cloudsOn }
                }
                PC3.Switch {
                    text: "Pulses and animation"
                    checked: !root.mode.pause
                    onToggled: root.setMode("--pause " + (checked ? "off" : "on"))
                }
                RowLayout {
                    Layout.fillWidth: true
                    PC3.Switch {
                        id: fullSpeed
                        text: "Full speed"
                        checked: !!root.mode.full
                        onToggled: root.setMode(checked ? "--full on --full-hours " + [0, 1, 4, 8][fullHours.currentIndex] : "--full off")
                        PC3.ToolTip.text: "Ignore the wallpaper's on-battery policy and its load guard for a while"; PC3.ToolTip.visible: hovered
                    }
                    FitCombo {
                        id: fullHours
                        model: ["until switched off", "for 1 hour", "for 4 hours", "for 8 hours"]
                        currentIndex: 1
                        enabled: !fullSpeed.checked
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 9
                    }
                    PC3.Label {
                        Layout.fillWidth: true; elide: Text.ElideRight; opacity: 0.6; font.pointSize: root.smallPt
                        text: !root.mode.full ? "" : root.mode.full_until ? "(load guard overridden, " + Math.max(1, Math.round((root.mode.full_until - root.nowSec) / 60)) + " min left)" : "(load guard overridden)"
                    }
                }

                Heading { text: "Layers on the map" }
                // a chip per layer: on when the wallpaper shows it and the widget is not hiding it; the dot is its
                // sources' health, as the Sources section below sees them. A click hides or shows it from here.
                Flow {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    // with "Plain map only" on, every chip is parked: dimmed and not clickable until it is off again
                    enabled: !root.mode.plain
                    opacity: root.mode.plain ? 0.35 : 1
                    Behavior on opacity { NumberAnimation { duration: 200 } }
                    Repeater {
                        model: root.layerChips
                        Rectangle {
                            id: lchip
                            required property var modelData
                            readonly property bool onMap: root.pending[modelData.key] !== undefined ? root.pending[modelData.key]
                                                        : root.layers === null || root.layers.indexOf(modelData.layer) >= 0
                            readonly property bool on: onMap
                            readonly property string worst: root.layerHealth(modelData.layer)
                            radius: height / 2
                            implicitHeight: lchipRow.implicitHeight + 8; implicitWidth: lchipRow.implicitWidth + 20
                            color: on ? Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, lchipHover.containsMouse ? 0.35 : 0.22)
                                      : Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, lchipHover.containsMouse ? 0.14 : 0.07)
                            border.width: 1; border.color: on ? Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, 0.7) : Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g, Kirigami.Theme.textColor.b, 0.25)
                            RowLayout {
                                id: lchipRow
                                anchors.centerIn: parent
                                spacing: Kirigami.Units.smallSpacing
                                Rectangle {
                                    Layout.preferredWidth: 7; Layout.preferredHeight: 7; radius: 4
                                    color: lchip.worst === "ok" ? Kirigami.Theme.positiveTextColor : lchip.worst === "warn" ? Kirigami.Theme.neutralTextColor
                                         : lchip.worst === "error" ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.disabledTextColor
                                }
                                PC3.Label { text: lchip.modelData.name; font.pointSize: root.smallPt; opacity: lchip.on ? 1 : 0.6 }
                            }
                            PC3.ToolTip.text: (lchip.on ? "On \u00b7 click to switch it off (the wallpaper's own switch)" : "Off \u00b7 click to switch it on (the wallpaper's own switch)")
                                              + (lchip.worst === "warn" ? "\nSome of its sources are not answering" : lchip.worst === "error" ? "\nNone of its sources are answering" : "")
                            PC3.ToolTip.visible: lchipHover.containsMouse
                            MouseArea {
                                id: lchipHover
                                anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: root.setWallpaper(lchip.modelData.key, !lchip.on)
                            }
                        }
                    }
                }
                PC3.Switch {
                    text: "Plain map only (every live layer off)"
                    checked: !!root.mode.plain
                    onToggled: root.setMode("--plain " + (checked ? "on" : "off"))
                }
                Note { text: "Each chip is the wallpaper's own switch for that layer - click to turn it on or off, the same as on the settings page. Plain map only, Pulses and Full speed are the widget's own: temporary, on top of the settings, and Clear overrides takes them back." }
                RowLayout {
                    PC3.Button { text: "Clear overrides"; icon.name: "edit-clear"; enabled: !!root.mode.pause || !!root.mode.plain || !!root.mode.full || root.mode.clouds === false || (root.mode.hide || []).length > 0 || (root.mode.cloud_opacity !== undefined && root.mode.cloud_opacity !== null); onClicked: root.setMode("--clear") }
                    PC3.ToolButton { icon.name: "view-refresh"; PC3.ToolTip.text: "Re-read the overrides"; PC3.ToolTip.visible: hovered; onClicked: root.refreshMode() }
                }
                Heading { text: "This widget" }
                // the widget's own behaviour, the same settings as its configuration page (Plasmoid.configuration writes through)
                RowLayout {
                    Layout.fillWidth: true
                    PC3.Label { font.pointSize: root.pt; text: "Text size" }
                    Item { Layout.fillWidth: true }
                    PC3.ComboBox {
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 8
                        model: ["Compact", "Normal", "Large", "Larger"]
                        currentIndex: root.textStep
                        onActivated: (i) => { Plasmoid.configuration.TextSize = i; refreshSoon.restart(); }
                        PC3.ToolTip.text: "The rows and the bubble; Normal is the desktop theme's own size"; PC3.ToolTip.visible: hovered
                    }
                }
                PC3.Switch {
                    text: "Ring the hovered event on the map"
                    checked: root.hoverHighlight
                    onToggled: Plasmoid.configuration.HoverHighlight = checked
                    PC3.ToolTip.text: "Hover a row and the wallpaper rings its event, with an arrow from the edge when it is off screen (the wallpaper's own switch is on Essentials)"; PC3.ToolTip.visible: hovered
                }
                RowLayout {
                    Layout.fillWidth: true
                    PC3.Switch {
                        text: "Fade when idle"
                        checked: Plasmoid.configuration.FadeIdle
                        onToggled: Plasmoid.configuration.FadeIdle = checked
                        PC3.ToolTip.text: "On the desktop: the whole widget fades to the opacity on the right once the pointer has been away for a few seconds"; PC3.ToolTip.visible: hovered
                    }
                    Item { Layout.fillWidth: true }
                    PC3.Slider {
                        id: idleOpacityQuick
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 7
                        from: 5; to: 100; stepSize: 5
                        value: Plasmoid.configuration.IdleOpacity
                        onMoved: Plasmoid.configuration.IdleOpacity = Math.round(value)
                        PC3.ToolTip.text: "Idle opacity (100 %: the plain look)"; PC3.ToolTip.visible: hovered
                    }
                    PC3.Label { font.pointSize: root.pt; text: Math.round(idleOpacityQuick.value) + " %"; Layout.preferredWidth: Kirigami.Units.gridUnit * 2.5 }
                }
                RowLayout {
                    Layout.fillWidth: true
                    PC3.Label { font.pointSize: root.pt; text: "Preview on hover" }
                    Item { Layout.fillWidth: true }
                    FitCombo {
                        Layout.preferredWidth: Kirigami.Units.gridUnit * 10
                        model: ["Off", "Details", "Details and pictures"]
                        currentIndex: root.previewMode
                        onActivated: function (i) { Plasmoid.configuration.Preview = i }
                    }
                }
                // ---- Sources: every data source and local file, as the wallpaper's own Status section sees them - the
                // former Status tab, folded under the controls; the header line is the summary, it opens by itself on a problem
                Kirigami.Separator { Layout.fillWidth: true; Layout.topMargin: Kirigami.Units.smallSpacing }
                property bool sourcesOpen: false
                readonly property int problemCount: root.checks.filter(function (c) { return c.state === "error" }).length
                onProblemCountChanged: if (problemCount > 0) sourcesOpen = true
                RowLayout {
                    Layout.fillWidth: true
                    PC3.ToolButton {
                        icon.name: mapControls.sourcesOpen ? "arrow-down" : "arrow-right"
                        onClicked: mapControls.sourcesOpen = !mapControls.sourcesOpen
                        Accessible.name: mapControls.sourcesOpen ? "Hide the sources" : "Show every source"
                        PC3.ToolTip.text: mapControls.sourcesOpen ? "Hide the sources" : "Show every source"; PC3.ToolTip.visible: hovered
                    }
                    Heading { text: "Sources"; Layout.topMargin: 0; MouseArea { anchors.fill: parent; onClicked: mapControls.sourcesOpen = !mapControls.sourcesOpen } }
                    PC3.Label {
                        Layout.fillWidth: true; elide: Text.ElideRight; opacity: 0.7; font.pointSize: root.smallPt
                        text: root.statusBusy ? (root.statusAt > 0 ? "Checking again\u2026 (last answers shown)" : "Checking every source\u2026") : root.checks.length === 0 ? "Not checked yet"
                            : (root.checks.filter(function (c) { return c.state === "error" }).length + " problems, "
                               + root.checks.filter(function (c) { return c.state === "warn" }).length + " notes"
                               + " \u00b7 checked " + root.ago(root.statusAt) + (root.statusVersion ? " \u00b7 helper " + root.statusVersion : ""))
                    }
                    PC3.ToolButton {
                        id: checkButton
                        icon.name: "view-refresh"; enabled: !root.statusBusy; onClicked: root.checkStatus(); PC3.ToolTip.text: "Check again"; PC3.ToolTip.visible: hovered
                        Accessible.name: "Check the sources again"
                        contentItem: Item { implicitWidth: Kirigami.Units.iconSizes.smallMedium; implicitHeight: implicitWidth
                            Kirigami.Icon { anchors.fill: parent; source: "view-refresh"; visible: !root.statusBusy; enabled: checkButton.enabled }
                            PC3.BusyIndicator { anchors.centerIn: parent; width: Kirigami.Units.gridUnit * 1.2; height: width; visible: root.statusBusy; running: visible && root.inFront } }
                    }
                }
                // what the last refresh could not do (a source that gave up its turn, a chart that failed): here, with the
                // sources, not above the event list - the list is for events
                PC3.Label { font.pointSize: root.smallPt; visible: mapControls.sourcesOpen && root.problems.length > 0; Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText; opacity: 0.75
                            text: "Last refresh: " + root.problems.join("; ") }
                PC3.Label { font.pointSize: root.pt; visible: mapControls.sourcesOpen && root.statusProblem !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText; text: root.statusProblem; color: Kirigami.Theme.negativeTextColor }
                // the list at its full height: the tab scrolls, not the list
                ColumnLayout {
                        visible: mapControls.sourcesOpen
                        Layout.fillWidth: true
                        spacing: 2
                        Repeater {
                        model: root.checks
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: Kirigami.Units.smallSpacing
                            readonly property bool pending: modelData.state === ""          // no answer yet
                            Rectangle {
                                Layout.alignment: Qt.AlignTop; Layout.topMargin: 5
                                width: 9; height: 9; radius: 4.5
                                color: pending ? Kirigami.Theme.disabledTextColor : modelData.state === "ok" ? Kirigami.Theme.positiveTextColor : modelData.state === "warn" ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.negativeTextColor
                                opacity: root.statusBusy ? 0.5 : 1
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0
                                RowLayout {
                                    Layout.fillWidth: true
                                    PC3.Label { font.pointSize: root.pt; Layout.fillWidth: true; text: modelData.name; textFormat: Text.PlainText; elide: Text.ElideRight; font.bold: !pending && modelData.state !== "ok" }
                                    PC3.Label { visible: root.statusBusy; text: "checking\u2026"; opacity: 0.5; font.pointSize: root.smallPt }
                                }
                                PC3.Label { Layout.fillWidth: true; visible: !pending; text: modelData.detail; textFormat: Text.PlainText; wrapMode: Text.Wrap; opacity: root.statusBusy ? 0.4 : 0.7; font.pointSize: root.smallPt }
                            }
                        }
                        }
                    }
                PC3.Label { visible: mapControls.sourcesOpen; Layout.fillWidth: true; wrapMode: Text.Wrap; opacity: 0.6; font.pointSize: root.smallPt
                            text: "Green: working. Yellow: something to download or a source that is slow or stale (the map keeps its last good data). Red: a source or file that is not working." }
                PC3.Button {
                    Layout.fillWidth: true
                    Layout.topMargin: Kirigami.Units.smallSpacing
                    text: "Open the wallpaper settings\u2026"; icon.name: "configure"
                    onClicked: exec.connectSource(root.helperShell + "widget --configure # " + Date.now())
                }
            }
            }

        }
    }
}
