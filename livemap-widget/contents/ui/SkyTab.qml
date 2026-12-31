/*
 * The Sky tab: the weather at the home place, sun and moon, tonight's sky - from `livemap-helper sky`, which the
 * helper builds from Open-Meteo and NOAA SWPC (each cached twenty minutes) with the sun, moon and passes computed
 * locally. Everything here is drawn as the helper sends it: the strings are already in the wallpaper's units and
 * clock, so this file only lays them out. Each day is a 24-hour strip: colour for the temperature hour by hour,
 * the night ends darkened, hatched bands where rain or snow is forecast, ticks at 6 / 12 / 18, a line for now on
 * today; hovering a strip opens a bubble with that hour's line.
 */
import QtQuick
import QtQuick.Window
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PC3
import org.kde.plasma.extras as PlasmaExtras
import org.kde.kirigami as Kirigami

ColumnLayout {
    id: sky
    property real pt: Kirigami.Theme.defaultFont.pointSize
    property real smallPt: Kirigami.Theme.smallFont.pointSize
    property string helperShell: ""
    property bool active: false                   // the tab is showing: fetch on first show, then every 20 min while shown
    property var doc: ({})
    property bool busy: false
    property real fetchedAt: 0
    readonly property bool ready: !!doc.days
    readonly property string problem: doc.problem || ""
    spacing: Kirigami.Units.smallSpacing

    // refresh(false): opening the tab - the helper's 20-minute cache decides whether the sources are asked.
    // refresh(true): the timer - the same, every 20 minutes. refresh(true, true): the Fetch again button - the
    // sources are asked again now (the helper allows that once a minute), so the ages really do go back to zero.
    function refresh(force, fresh) {
        if (busy) return;
        if (!force && Date.now() / 1000 - fetchedAt < 600) return;
        busy = true;
        exec.connectSource(helperShell + "sky" + (fresh ? " --fresh" : "") + " # " + Date.now());
    }
    onActiveChanged: { if (active) refresh(false); radarShow(radarOpen && active); }
    Timer { interval: 20 * 60 * 1000; running: sky.active; repeat: true; onTriggered: sky.refresh(true) }
    Timer { interval: 60 * 1000; running: sky.active && sky.ready; repeat: true; onTriggered: sky.tick = Date.now() }   // the now line moves, the ages age
    property real tick: Date.now()
    Exec {
        id: exec
        onNewData: function (source, data) {
            disconnectSource(source);
            sky.busy = false;
            try {
                sky.doc = JSON.parse(data.stdout);
                sky.fetchedAt = Date.now() / 1000;
            } catch (e) {
                sky.doc = { problem: "The helper did not answer: " + String(data.stderr || data.stdout).trim().split("\n").pop() };
            }
        }
    }
    // how old each source's answer is: plain under an hour, amber to three hours, red beyond
    function ageColor(minutes) {
        if (minutes === null || minutes === undefined) return Kirigami.Theme.negativeTextColor;
        return minutes < 60 ? Kirigami.Theme.textColor : minutes < 180 ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.negativeTextColor;
    }
    function iconFor(name, day) {
        return name === "sun" ? (day === false ? "weather-clear-night" : "weather-clear") : name === "partly" ? (day === false ? "weather-few-clouds-night" : "weather-few-clouds")
             : name === "cloud" ? "weather-clouds" : name === "fog" ? "weather-fog" : name === "rain" ? "weather-showers" : name === "snow" ? "weather-snow"
             : name === "sleet" ? "weather-snow-rain" : name === "storm" ? "weather-storm" : "weather-clouds";
    }
    // temperature colour for a strip cell: cold blue through grey to warm gold, by the week's range
    function tempColor(t) {
        if (t === null || t === undefined) return "transparent";
        var cold = Qt.rgba(0.23, 0.44, 0.64, 1), mid = Qt.rgba(0.55, 0.58, 0.60, 1), warm = Qt.rgba(0.95, 0.79, 0.41, 1);
        return t < 0.5 ? Qt.tint(cold, Qt.rgba(mid.r, mid.g, mid.b, t * 2)) : Qt.tint(mid, Qt.rgba(warm.r, warm.g, warm.b, (t - 0.5) * 2));
    }

    // ---- the "?" beside a line, and the bubble it opens: what the scale means ----
    property string infoTopic: ""
    property var infoAnchor: null
    component InfoButton: PC3.ToolButton {
        id: ib
        property string topic: ""
        Accessible.name: "About " + topic
        visible: true
        enabled: topic !== ""
        opacity: topic === "" ? 0 : (sky.infoTopic === topic ? 1 : 0.5)
        icon.name: "help-contextual"
        implicitWidth: Kirigami.Units.iconSizes.small + 6; implicitHeight: implicitWidth
        // the bubble opens on hover after a moment and closes a moment after the pointer has left both the ? and the
        // bubble - so a bubble that lands beside the pointer never flickers; a click keeps it until the next click
        hoverEnabled: true
        property bool pinned: false
        Timer { id: openSoon; interval: 350; onTriggered: if (ib.hovered) { sky.infoTopic = ib.topic; sky.infoAnchor = ib; } }
        Timer { id: closeSoon; interval: 400; onTriggered: if (!ib.pinned && !ib.hovered && !sky.bubbleHovered && sky.infoTopic === ib.topic) { sky.infoTopic = ""; sky.infoAnchor = null; } }
        onHoveredChanged: { if (hovered) { closeSoon.stop(); openSoon.restart(); } else closeSoon.restart(); }
        onClicked: { if (pinned) { pinned = false; sky.infoTopic = ""; sky.infoAnchor = null; } else { pinned = true; sky.infoTopic = topic; sky.infoAnchor = ib; } }
        Connections { target: sky; function onInfoTopicChanged() { if (sky.infoTopic !== ib.topic) ib.pinned = false; } function onBubbleHoveredChanged() { if (!sky.bubbleHovered && sky.infoTopic === ib.topic) closeSoon.restart(); } }
    }
    property bool bubbleHovered: false
    // each topic: a title, a line of context, and rows [range, meaning, colour] where there is a scale
    readonly property var infoText: ({
        air: { title: "Air quality index", note: sky.doc.tonight && sky.doc.tonight.air_scale === "eu"
                   ? "The European AQI (EEA): 0 to 100 and beyond, from the worst of the main pollutants over the hour. Shown with kilometres; miles switch to the US scale."
                   : "The US AQI (EPA): 0 to 500, from the worst of the main pollutants. Shown with miles; kilometres switch to the European scale.",
               rows: sky.doc.tonight && sky.doc.tonight.air_scale === "eu"
                   ? [["0 – 20", "good", "#50f0e6"], ["20 – 40", "fair", "#50ccaa"], ["40 – 60", "moderate", "#f0e641"], ["60 – 80", "poor", "#ff5050"], ["80 – 100", "very poor", "#960032"], ["over 100", "extremely poor", "#7d2181"]]
                   : [["0 – 50", "good", "#00e400"], ["51 – 100", "moderate", "#ffff00"], ["101 – 150", "unhealthy for sensitive groups", "#ff7e00"], ["151 – 200", "unhealthy", "#ff0000"], ["201 – 300", "very unhealthy", "#8f3f97"], ["301 – 500", "hazardous", "#7e0023"]] },
        kp: { title: "Kp and the aurora", note: "The planetary K index, 0 to 9, says how disturbed Earth's magnetic field is right now (NOAA, every three hours). The higher it is, the further from the poles the aurora reaches; the latitudes are rough and need a dark, clear northern (or southern) horizon.",
              rows: [["Kp 0 – 2", "quiet · aurora near the Arctic circle, about 66° and up", "#4caf50"], ["Kp 3 – 4", "unsettled · down to about 55° (Scotland, Alberta)", "#8bc34a"], ["Kp 5", "minor storm (G1) · about 50° (Seattle, Paris)", "#ffeb3b"], ["Kp 6", "moderate storm (G2) · about 45° (Oregon, Milan)", "#ff9800"], ["Kp 7 – 8", "strong to severe (G3 – G4) · about 40° (Denver, Madrid)", "#f44336"], ["Kp 9", "extreme (G5) · the deep south and beyond", "#9c27b0"]] },
        uv: { title: "UV index", note: "The World Health Organization's scale for the day's peak sunburn strength.",
              rows: [["0 – 2", "low · no protection needed", "#4caf50"], ["3 – 5", "moderate · hat and sunscreen at midday", "#ffeb3b"], ["6 – 7", "high · cover up, seek shade at midday", "#ff9800"], ["8 – 10", "very high · extra care, burns quickly", "#f44336"], ["11 +", "extreme · stay out of the sun", "#9c27b0"]] },
        dark: { title: "Dark for satellites", note: "The hours when the sun is more than 6° below the horizon (civil dusk to civil dawn): dark enough to see a sunlit satellite. A visible pass is one in these hours while the station is still in sunlight; the moon and clouds decide the rest.", rows: [] },
        pressure: { title: "Pressure and its trend", note: "Sea-level pressure now, and whether it has moved more than about a hectopascal in the last three hours. Falling usually means weather is on the way, rising that it is clearing; the rate matters more than the number.",
                    rows: [["rising", "clearing, drier, often windier", "#4caf50"], ["steady", "no change coming soon", "#9e9e9e"], ["falling", "cloud, rain or wind on the way", "#ff9800"]] },
        moon: { title: "The moon", note: "The phase and how much of the disc is lit, from a standard approximation (within half a day). A bright moon washes out faint satellites and the aurora; the dark half of the month is best for both.", rows: [] },
        cloud: { title: "Cloud cover tonight", note: "The forecast's average cloud cover through the dark hours. Under about 25 % is clear enough for satellite spotting; over 85 % there is nothing to see.", rows: [] },
        sources: { title: "Where this comes from", note: "Forecast and air quality from Open-Meteo, the planetary K index from NOAA's Space Weather Prediction Center; each fetched at most every 20 minutes by the wallpaper's helper and kept, so an outage shows the last answer with its age (the line under the place name). Sunrise, sunset, the moon and the satellite passes are computed on this machine from the home place. Units and the clock follow the wallpaper's Units page.", rows: [] },
        pass: { title: "Visible passes", note: "When the ISS or Tiangong crosses your sky after dusk or before dawn while still lit by the sun: where it rises, how high it gets (90° is overhead), where it sets and for how long. It looks like a bright, steady, fast star; no blinking.", rows: [] }
    })
    // The "?" bubble is its own window beside the ? - on the map, since the ? sits at the popup's right edge - placed
    // by Plasma (on Wayland a window cannot place itself by screen coordinates). It used to flicker when it landed
    // under the pointer; now it closes only once the pointer has left both the ? and the bubble, with a grace period.
    // ---- rain radar: the last hour round the home place as a loop, in a pop-up beside the Radar button ----
    // The helper fetches RainViewer's tiles (nine per frame) and composes each frame over a dark base map, a file
    // per frame; the widget only cycles pictures. Asked when the pop-up opens and every ten minutes while it stays open.
    property bool radarOpen: false
    property var radar: ({})
    property bool radarBusy: false
    property string radarProblem: ""
    property int radarFrame: 0
    property bool radarPlaying: true
    readonly property var radarFrames: radar.frames || []
    function radarFetch() {
        if (helperShell === "" || radarBusy) return;
        radarBusy = true;
        radarExec.connectSource(helperShell + "radar # " + Date.now());
    }
    Exec {
        id: radarExec
        onNewData: function (source, data) {
            disconnectSource(source);
            sky.radarBusy = false;
            try {
                var r = JSON.parse(data.stdout);
                if (r.problem) { sky.radarProblem = r.problem; return; }
                sky.radarProblem = r.errors && r.errors.length > 0 && (!r.frames || r.frames.length === 0) ? r.errors.join("; ") : "";
                sky.radar = r;
                sky.radarFrame = Math.max(0, (r.frames || []).length - 1);
            } catch (e) { sky.radarProblem = "The helper did not answer properly"; }
        }
    }
    onRadarOpenChanged: { if (radarOpen) radarFetch(); radarShow(radarOpen && active); }
    // the radar closes when the user has gone elsewhere: neither the desktop's window nor the radar's is active
    readonly property var deskWindow: sky.Window.window
    Connections { target: sky.deskWindow; function onActiveChanged() { radarAway.restart(); } }
    Connections { target: radarDialog; function onActiveChanged() { radarAway.restart(); } }
    Timer { id: radarAway; interval: 150; onTriggered: if (sky.radarOpen && !(sky.deskWindow && sky.deskWindow.active) && !radarDialog.active) sky.radarOpen = false }
    Timer { interval: 10 * 60 * 1000; running: sky.radarOpen && sky.active; repeat: true; onTriggered: sky.radarFetch() }
    Timer { interval: 90000; running: sky.radarBusy; onTriggered: { sky.radarBusy = false; sky.radarProblem = sky.radarProblem || "The radar did not answer in time"; } }
    // the loop: half a second a frame, a longer hold on the newest
    Timer {
        interval: sky.radarFrame >= sky.radarFrames.length - 1 ? 1500 : 500
        running: sky.radarOpen && sky.active && sky.radarPlaying && sky.radarFrames.length > 1
        repeat: true
        onTriggered: sky.radarFrame = (sky.radarFrame + 1) % sky.radarFrames.length
    }
    // the box's width in the wallpaper's distance unit (Units page: km, miles or nautical miles), rounded to tens
    function radarAcross() {
        var km = 1500 * Math.cos((sky.radar.home ? sky.radar.home[0] : 40) * Math.PI / 180) / 0.79;
        var unit = (sky.doc.units || [0, 0, 0, 0])[0];
        return unit === 1 ? Math.round(km * 0.621371 / 10) * 10 + " miles" : unit === 2 ? Math.round(km * 0.539957 / 10) * 10 + " nautical miles" : Math.round(km / 10) * 10 + " km";
    }
    // the frame's time in this desktop's zone, named ("10:30 pm PST"), and how long ago that was by the widget's clock
    function radarTime(f) {
        if (!f) return "";
        var d = new Date(f.time * 1000);
        var ago = Math.round((sky.tick / 1000 - f.time) / 60);
        return Qt.formatTime(d, ((sky.doc.units || [0, 0, 0, 0])[2]) ? "h:mm ap" : "HH:mm") + " " + Qt.formatTime(d, "t")
            + (f.nowcast ? " · forecast" : ago <= 0 ? " · now" : " · " + ago + " min ago");
    }
    // The radar is a window the user opened with a click, so it stays while the pointer wanders and closes on the X,
    // on the Radar button again, or on a click anywhere outside it (an applet popup: on its own desktop, not above
    // every other window as a tooltip would be). It sits beside the widget, on the side away from the screen edge,
    // through an anchor as wide as the tab (the way the Events bubble is placed); shown and hidden by hand rather
    // than bound, because a popup that closes itself would break the binding.
    Item { id: radarAnchor; parent: radarButton; height: parent.height; opacity: 0 }
    function radarShow(on) {
        if (!on) { radarDialog.visible = false; return; }
        var left = sky.mapToItem(radarButton, 0, 0).x;
        radarAnchor.x = left; radarAnchor.width = sky.width;
        var win = sky.Window.window;
        var mine = sky.mapToItem(null, sky.width / 2, 0).x;
        radarDialog.location = win && mine > win.width / 2 ? PlasmaCore.Types.RightEdge : PlasmaCore.Types.LeftEdge;
        radarDialog.visualParent = null; radarDialog.visualParent = radarAnchor;
        radarDialog.visible = true;
    }
    PlasmaCore.Dialog {
        id: radarDialog
        type: PlasmaCore.Dialog.AppletPopup
        location: PlasmaCore.Types.LeftEdge
        backgroundHints: PlasmaCore.Dialog.SolidBackground
        hideOnWindowDeactivate: true
        visible: false
        onVisibleChanged: if (!visible && sky.radarOpen) sky.radarOpen = false     // closed by a click outside: the button follows
        mainItem: ColumnLayout {
            id: radarColumn
            width: Kirigami.Units.gridUnit * 26
            height: implicitHeight
            spacing: Kirigami.Units.smallSpacing
            RowLayout {
                Layout.fillWidth: true
                PC3.Label { font.pointSize: sky.pt; text: "Rain radar · " + (sky.doc.name || "home"); font.bold: true; Layout.fillWidth: true; elide: Text.ElideRight }
                PC3.Label { text: sky.radarTime(sky.radarFrames[sky.radarFrame]); opacity: 0.8; font.pointSize: sky.smallPt
                            PC3.ToolTip.text: "The frame's time, in this computer's time zone"; PC3.ToolTip.visible: hovered
                            HoverHandler { id: radarTimeHover } property bool hovered: radarTimeHover.hovered }
                PC3.ToolButton { icon.name: sky.radarPlaying ? "media-playback-pause" : "media-playback-start"; onClicked: sky.radarPlaying = !sky.radarPlaying
                                 Accessible.name: sky.radarPlaying ? "Pause the radar loop" : "Play the radar loop"; PC3.ToolTip.text: Accessible.name; PC3.ToolTip.visible: hovered; enabled: sky.radarFrames.length > 1 }
                PC3.ToolButton {
                    id: radarRefresh
                    Accessible.name: "Fetch the latest radar frames"
                    icon.name: "view-refresh"; enabled: !sky.radarBusy; onClicked: sky.radarFetch(); PC3.ToolTip.text: "Fetch the latest frames"; PC3.ToolTip.visible: hovered
                    contentItem: Item { implicitWidth: Kirigami.Units.iconSizes.smallMedium; implicitHeight: implicitWidth
                        Kirigami.Icon { anchors.fill: parent; source: "view-refresh"; visible: !sky.radarBusy; enabled: radarRefresh.enabled }
                        PC3.BusyIndicator { anchors.centerIn: parent; width: Kirigami.Units.gridUnit * 1.2; height: width; visible: sky.radarBusy; running: visible && sky.radarOpen } }
                }
                PC3.ToolButton { icon.name: "window-close"; onClicked: sky.radarOpen = false; Accessible.name: "Close the radar"; PC3.ToolTip.text: Accessible.name; PC3.ToolTip.visible: hovered }
            }
            Item {
                Layout.fillWidth: true
                Layout.preferredHeight: width
                Rectangle { anchors.fill: parent; color: "#0a101a"; radius: 3 }
                // every frame loaded once and kept, the current one shown: switching one Image's source would blank
                // between frames while the next loads
                Repeater {
                    model: sky.radarFrames
                    Image {
                        required property var modelData
                        required property int index
                        anchors.fill: parent
                        visible: index === Math.min(sky.radarFrame, sky.radarFrames.length - 1)
                        source: modelData.file
                        fillMode: Image.PreserveAspectFit
                        cache: true; asynchronous: true; smooth: true
                    }
                }
                PC3.BusyIndicator { anchors.centerIn: parent; visible: sky.radarBusy && sky.radarFrames.length === 0; running: visible }
                PC3.Label {
                    font.pointSize: sky.pt
                    anchors.centerIn: parent; width: parent.width * 0.8; wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter
                    visible: !sky.radarBusy && sky.radarFrames.length === 0
                    text: sky.radarProblem || "No radar pictures yet"
                }
            }
            // the frame scrubber: one tick per frame
            PC3.Slider {
                Layout.fillWidth: true
                visible: sky.radarFrames.length > 1
                from: 0; to: Math.max(0, sky.radarFrames.length - 1); stepSize: 1
                value: sky.radarFrame
                onMoved: { sky.radarPlaying = false; sky.radarFrame = Math.round(value); }
            }
            PC3.Label {
                Layout.fillWidth: true; wrapMode: Text.Wrap; opacity: 0.7; font.pointSize: sky.smallPt
                text: sky.radarFrames.length === 0 ? ""
                    : (sky.radar.echoes > 0.002 ? "Rain or snow in the box over the last hour." : "Nothing on the radar in the last hour - either dry, or no weather service shares a radar for this area (the oceans, most of Africa and much of Asia have none).")
                      + " About " + sky.radarAcross() + " across; the ring is home."
                      + (sky.radar.errors && sky.radar.errors.length > 0 ? " Some frames could not be fetched: " + sky.radar.errors[0] : "")
            }
            PC3.Label { text: "Radar: RainViewer · the national weather services' composites · a frame every 10 min"; opacity: 0.5; font.pointSize: sky.smallPt; Layout.fillWidth: true; wrapMode: Text.Wrap }
        }
    }

    PlasmaCore.Dialog {
        id: infoDialog
        type: PlasmaCore.Dialog.Tooltip
        location: PlasmaCore.Types.LeftEdge        // beside the ? - to its right, which is just outside the popup; Plasma flips it at a screen edge
        backgroundHints: PlasmaCore.Dialog.SolidBackground
        hideOnWindowDeactivate: false
        visible: sky.infoTopic !== "" && sky.infoAnchor !== null && sky.active
        visualParent: sky.infoAnchor
        mainItem: ColumnLayout {
            id: infoColumn
            width: Kirigami.Units.gridUnit * 24
            height: implicitHeight
            spacing: Kirigami.Units.smallSpacing
            readonly property var info: sky.infoText[sky.infoTopic] || ({ title: "", note: "", rows: [] })
            HoverHandler { onHoveredChanged: sky.bubbleHovered = hovered }
            PC3.Label { font.pointSize: sky.pt; text: infoColumn.info.title; font.bold: true }
            PC3.Label { Layout.fillWidth: true; wrapMode: Text.Wrap; text: infoColumn.info.note; font.pointSize: sky.smallPt; opacity: 0.85 }
            Repeater {
                model: infoColumn.info.rows
                RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing
                    Rectangle { Layout.preferredWidth: 10; Layout.preferredHeight: 10; radius: 2; color: modelData[2] }
                    PC3.Label { text: modelData[0]; font.pointSize: sky.smallPt; Layout.preferredWidth: Kirigami.Units.gridUnit * 4.5 }
                    PC3.Label { Layout.fillWidth: true; wrapMode: Text.Wrap; text: modelData[1]; font.pointSize: sky.smallPt; opacity: 0.85 }
                }
            }
        }
    }

    // ---- placeholder states ----
    PlasmaExtras.PlaceholderMessage {
        visible: !sky.ready
        Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumHeight: 0; Layout.maximumHeight: 1e9
        iconName: sky.problem !== "" ? "weather-none-available" : "weather-clear"
        text: sky.problem !== "" ? (sky.problem.indexOf("No home place") === 0 ? "No home place yet" : "No forecast") : sky.busy ? "Asking for the forecast…" : "Your sky"
        explanation: sky.problem !== "" ? sky.problem : "The weather, sun and moon at your home place, and what tonight's sky holds."
        helpfulAction: Kirigami.Action {
            visible: !sky.busy
            text: sky.problem.indexOf("No home place") === 0 ? "Open the wallpaper settings" : "Try again"; icon.name: sky.problem.indexOf("No home place") === 0 ? "configure" : "view-refresh"
            onTriggered: { if (sky.problem.indexOf("No home place") === 0) exec.connectSource(sky.helperShell + "widget --configure # " + Date.now()); else sky.refresh(true); }
        }
    }

    // ---- the tab ----
    PC3.ScrollView {
        id: scroll
        visible: sky.ready
        Layout.fillWidth: true; Layout.fillHeight: true
        contentWidth: availableWidth
        QQC2.ScrollBar.horizontal.policy: QQC2.ScrollBar.AlwaysOff     // nothing here may be wider than the tab
        ColumnLayout {
            width: scroll.availableWidth
            spacing: Kirigami.Units.smallSpacing
            readonly property var d: sky.doc
            readonly property var now: sky.doc.now || ({})
            readonly property var ages: sky.doc.ages || ({})

            // the place, the time there, and how old each source's answer is
            RowLayout {
                Layout.fillWidth: true
                PC3.Label { font.pointSize: sky.pt; text: parent.parent.d.name || ""; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
                PC3.Label { text: (parent.parent.now.time || "") + (parent.parent.d.timezone ? " · " + parent.parent.d.timezone.replace(/_/g, " ") : ""); opacity: 0.6; font.pointSize: sky.smallPt }
                PC3.ToolButton {
                    id: radarButton
                    icon.name: "weather-showers"; text: "Radar"; display: PC3.AbstractButton.TextBesideIcon
                    checkable: true; checked: sky.radarOpen
                    onToggled: sky.radarOpen = checked
                    PC3.ToolTip.text: "The last hour of weather radar round " + (sky.doc.name || "the home place") + " (RainViewer)"; PC3.ToolTip.visible: hovered && !sky.radarOpen
                }
                // the spinner turns on the button itself while the fetch runs, like the Events tab's: nothing in the row moves
                PC3.ToolButton {
                    id: skyRefresh
                    Accessible.name: "Fetch the weather again"
                    icon.name: "view-refresh"; enabled: !sky.busy; onClicked: sky.refresh(true, true); PC3.ToolTip.text: "Fetch again from the sources (Open-Meteo, SWPC)"; PC3.ToolTip.visible: hovered
                    contentItem: Item { implicitWidth: Kirigami.Units.iconSizes.smallMedium; implicitHeight: implicitWidth
                        Kirigami.Icon { anchors.fill: parent; source: "view-refresh"; visible: !sky.busy; enabled: skyRefresh.enabled }
                        PC3.BusyIndicator { anchors.centerIn: parent; width: Kirigami.Units.gridUnit * 1.2; height: width; visible: sky.busy; running: visible && sky.active } }
                }
                InfoButton { topic: "sources" }
            }
            Flow {
                Layout.fillWidth: true
                spacing: Kirigami.Units.largeSpacing
                Repeater {
                    model: [["Forecast", "forecast"], ["Air quality", "air"], ["Kp", "kp"]]
                    PC3.Label {
                        required property var modelData
                        readonly property var a: (sky.doc.ages || ({}))[modelData[1]] || ({})
                        font.pointSize: sky.smallPt
                        text: modelData[0] + " " + (a.age || "no data yet") + (a.error ? " · could not be fetched" : "")
                        color: sky.ageColor(a.minutes)
                        opacity: a.minutes !== null && a.minutes !== undefined && a.minutes < 60 ? 0.7 : 1
                        PC3.ToolTip.text: a.error || ""; PC3.ToolTip.visible: a.error ? hover.containsMouse : false
                        MouseArea { id: hover; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
                    }
                }
            }

            // now
            RowLayout {
                Layout.fillWidth: true
                spacing: Kirigami.Units.largeSpacing
                readonly property var now: parent.now
                Kirigami.Icon { source: sky.iconFor(parent.now.icon, parent.now.is_day); implicitWidth: Kirigami.Units.iconSizes.huge; implicitHeight: implicitWidth }
                ColumnLayout {
                    spacing: 0
                    PC3.Label { text: parent.parent.now.temp || ""; font.pointSize: sky.pt * 2.6; font.weight: Font.Light }
                    PC3.Label { font.pointSize: sky.pt; text: (parent.parent.now.words || "") + " · feels like " + (parent.parent.now.feels || "") + " · high " + (parent.parent.now.high || "") + ", low " + (parent.parent.now.low || ""); opacity: 0.8; wrapMode: Text.Wrap; Layout.fillWidth: true }
                }
                Item { Layout.fillWidth: true }
                ColumnLayout {
                    spacing: 0
                    Layout.alignment: Qt.AlignRight
                    PC3.Label { horizontalAlignment: Text.AlignRight; Layout.fillWidth: true; opacity: 0.8; font.pointSize: sky.smallPt; text: "Wind " + (parent.parent.now.wind || "") }
                    PC3.Label { horizontalAlignment: Text.AlignRight; Layout.fillWidth: true; opacity: 0.8; font.pointSize: sky.smallPt; text: "Humidity " + (parent.parent.now.humidity || "") + " · cloud " + (parent.parent.now.cloud || "") }
                    RowLayout {
                        Layout.alignment: Qt.AlignRight; spacing: 2
                        PC3.Label { opacity: 0.8; font.pointSize: sky.smallPt; text: "Pressure " + (parent.parent.parent.now.pressure || "") + (parent.parent.parent.now.trend ? ", " + parent.parent.parent.now.trend : "") }
                        InfoButton { topic: "pressure" }
                    }
                    RowLayout {                                    // the air is a condition of now, like the wind, not of the night sky
                        Layout.alignment: Qt.AlignRight; spacing: 2
                        visible: !!(sky.doc.tonight || ({})).air
                        PC3.Label { opacity: 0.8; font.pointSize: sky.smallPt; text: "Air " + ((sky.doc.tonight || ({})).air || "") }
                        InfoButton { topic: "air" }
                    }
                }
            }

            // the next days: a strip each
            PC3.Label { text: "The next days"; font.bold: true; font.capitalization: Font.AllUppercase; font.letterSpacing: 0.5; font.pointSize: sky.smallPt; opacity: 0.6; Layout.topMargin: Kirigami.Units.smallSpacing }
            GridLayout {
                Layout.fillWidth: true
                columns: 5
                columnSpacing: Kirigami.Units.smallSpacing
                rowSpacing: 2
                // the scale over the strip column
                Item { Layout.preferredWidth: Kirigami.Units.gridUnit * 4.2; implicitHeight: 1 }
                Item { Layout.preferredWidth: Kirigami.Units.iconSizes.small; implicitHeight: 1 }
                Item {
                    id: scaleRow
                    Layout.fillWidth: true; implicitHeight: Kirigami.Units.gridUnit * 0.9
                    readonly property bool clock12: !!((sky.doc.units || [0, 0, 0, 0])[2])
                    Repeater {
                        model: [[0, "12 am", "0"], [6, "6 am", "6"], [12, "noon", "12"], [18, "6 pm", "18"], [24, "", "24"]]
                        PC3.Label {
                            required property var modelData
                            x: modelData[0] === 0 ? 0 : modelData[0] === 24 ? scaleRow.width - width : scaleRow.width * modelData[0] / 24 - width / 2
                            y: 0
                            text: scaleRow.clock12 && modelData[1] !== "" ? modelData[1] : modelData[2]
                            opacity: 0.5; font.pointSize: sky.smallPt * 0.9
                        }
                    }
                }
                PC3.Label { text: "high / low"; opacity: 0.5; font.pointSize: sky.smallPt * 0.9; horizontalAlignment: Text.AlignRight; Layout.preferredWidth: Kirigami.Units.gridUnit * 5.5 }
                PC3.Label { text: "rain"; opacity: 0.5; font.pointSize: sky.smallPt * 0.9; horizontalAlignment: Text.AlignRight; Layout.preferredWidth: Kirigami.Units.gridUnit * 2.6 }

            }
            // the rows (a Repeater cannot emit five grid cells per day, so the rows are a column of their own), in an
            // Item so that the one hour bubble can be drawn after - and so over - every row
            Item {
                id: rowsBox
                Layout.fillWidth: true
                implicitHeight: rows.implicitHeight
                // the hover: which strip and which hour; the bubble below reads these
                property var hoverStrip: null
                property var hoverDay: null
                property int hoverHour: 0
            ColumnLayout {
                id: rows
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                spacing: 2
                Repeater {
                    model: sky.doc.days || []
                    delegate: RowLayout {
                        id: dayRow
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        spacing: Kirigami.Units.smallSpacing
                        PC3.Label { text: dayRow.modelData.short; Layout.preferredWidth: Kirigami.Units.gridUnit * 4.2; elide: Text.ElideRight
                            font.pointSize: sky.pt
                                    PC3.ToolTip.text: dayRow.modelData.name + " · " + dayRow.modelData.words; PC3.ToolTip.visible: dayHover.containsMouse
                                    MouseArea { id: dayHover; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton } }
                        Kirigami.Icon { source: sky.iconFor(dayRow.modelData.icon, true); implicitWidth: Kirigami.Units.iconSizes.small; implicitHeight: implicitWidth }
                        // the strip
                        Item {
                            id: strip
                            Layout.fillWidth: true
                            implicitHeight: Math.round(Kirigami.Units.gridUnit * 0.8)
                            readonly property var cells: dayRow.modelData.cells || []
                            readonly property real sunrise: dayRow.modelData.sunrise_h === null || dayRow.modelData.sunrise_h === undefined ? -1 : dayRow.modelData.sunrise_h
                            readonly property real sunset: dayRow.modelData.sunset_h === null || dayRow.modelData.sunset_h === undefined ? -1 : dayRow.modelData.sunset_h
                            Rectangle { anchors.fill: parent; radius: 3; color: Qt.rgba(0, 0, 0, 0.25); clip: true
                                Row {
                                    anchors.fill: parent
                                    Repeater {
                                        model: strip.cells
                                        Rectangle {
                                            required property var modelData
                                            width: strip.width / 24; height: strip.height
                                            color: sky.tempColor(modelData ? modelData.t : null)
                                            // rain or snow over this hour: hatching whose strength is the chance
                                            Rectangle {
                                                anchors.fill: parent
                                                visible: !!modelData && modelData.p > 0.15
                                                // the band: at least a third strong once there is any rain, so it reads against the temperature colour
                                                color: modelData && modelData.snow ? Qt.rgba(0.92, 0.95, 0.98, Math.max(0.35, Math.min(0.9, (modelData ? modelData.p : 0)))) : Qt.rgba(0.25, 0.6, 0.95, Math.max(0.35, Math.min(0.9, (modelData ? modelData.p : 0))))
                                                Canvas {
                                                    anchors.fill: parent
                                                    onPaint: { var c = getContext("2d"); c.clearRect(0, 0, width, height); c.strokeStyle = "rgba(255,255,255,0.6)"; c.lineWidth = 1.5;
                                                               for (var x = -height; x < width + height; x += 5) { c.beginPath(); c.moveTo(x, height); c.lineTo(x + height, 0); c.stroke(); } }
                                                }
                                            }
                                        }
                                    }
                                }
                                // night: before sunrise and after sunset
                                Rectangle { x: 0; y: 0; height: parent.height; width: strip.sunrise >= 0 ? strip.sunrise / 24 * parent.width : 0; color: Qt.rgba(0, 0, 0, 0.5) }
                                Rectangle { x: strip.sunset >= 0 ? strip.sunset / 24 * parent.width : parent.width; y: 0; height: parent.height; width: parent.width - x; color: Qt.rgba(0, 0, 0, 0.5) }
                                // the hour ticks
                                Repeater { model: [6, 12, 18]; Rectangle { required property int modelData; x: modelData / 24 * strip.width; y: 0; width: 1; height: strip.height; color: Qt.rgba(1, 1, 1, 0.3) } }
                                // now, on today
                                Rectangle {
                                    visible: dayRow.index === 0 && sky.doc.now_h !== null && sky.doc.now_h !== undefined
                                    readonly property real h: sky.doc.now_h === null || sky.doc.now_h === undefined ? 0 : sky.doc.now_h + (sky.tick / 1000 - (sky.doc.at || sky.tick / 1000)) / 3600
                                    x: Math.max(0, Math.min(strip.width - 3, h / 24 * strip.width)); y: -2; width: 3; height: strip.height + 4
                                    color: "white"
                                    Rectangle { anchors.fill: parent; anchors.margins: -2; color: "transparent"; border.color: Qt.rgba(0, 0, 0, 0.6); border.width: 2; z: -1 }
                                }
                                // the hover: which hour; the bubble is drawn in the popup itself, above the strip (below it for the
                                // first rows), so it never sits under the pointer - a tooltip window there flickered on and off
                                MouseArea {
                                    id: stripHover
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    acceptedButtons: Qt.NoButton
                                    readonly property int hour: Math.max(0, Math.min(23, Math.floor(mouseX / width * 24)))
                                    onContainsMouseChanged: { if (containsMouse) { rowsBox.hoverStrip = strip; rowsBox.hoverDay = dayRow.modelData; rowsBox.hoverHour = hour; } else if (rowsBox.hoverStrip === strip) rowsBox.hoverStrip = null; }
                                    onHourChanged: if (containsMouse) rowsBox.hoverHour = hour
                                }
                                Rectangle { visible: stripHover.containsMouse; x: stripHover.hour / 24 * strip.width; y: 0; width: strip.width / 24; height: strip.height; color: "transparent"; border.color: "white"; border.width: 1 }
                            }
                        }
                        PC3.Label { Layout.preferredWidth: Kirigami.Units.gridUnit * 5.5; horizontalAlignment: Text.AlignRight
                            font.pointSize: sky.pt
                                    text: dayRow.modelData.high + " / " + dayRow.modelData.low }
                        PC3.Label { Layout.preferredWidth: Kirigami.Units.gridUnit * 2.6; horizontalAlignment: Text.AlignRight; text: dayRow.modelData.chance; color: Kirigami.Theme.linkColor
                            font.pointSize: sky.pt
                                    PC3.ToolTip.text: dayRow.modelData.rain + " expected"; PC3.ToolTip.visible: rainHover.containsMouse
                                    MouseArea { id: rainHover; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton } }
                    }
                }
            }
            // the hour bubble: beside the hovered hour - to its right, or to its left near the end of the strip - so it is
            // never under the pointer; centred on the strip and kept inside the block of rows, so it never covers the
            // hour scale or the text below; drawn last, so it is over every strip; opaque, so it can be read
            Rectangle {
                id: hourBubble
                visible: rowsBox.hoverStrip !== null
                z: 100
                readonly property var day: rowsBox.hoverDay || ({})
                readonly property var cell: (day.cells || [])[rowsBox.hoverHour] || null
                readonly property string line: (day.lines || [])[rowsBox.hoverHour] || ""
                readonly property real pad: Kirigami.Units.largeSpacing
                readonly property point at: rowsBox.hoverStrip ? rowsBox.hoverStrip.mapToItem(rowsBox, 0, 0) : Qt.point(0, 0)
                readonly property real stripW: rowsBox.hoverStrip ? rowsBox.hoverStrip.width : 0
                readonly property real stripH: rowsBox.hoverStrip ? rowsBox.hoverStrip.height : 0
                readonly property real hourX: at.x + rowsBox.hoverHour / 24 * stripW
                readonly property real gap: Kirigami.Units.largeSpacing
                width: Math.min(rowsBox.width, bubbleIcon.width + Kirigami.Units.largeSpacing + Math.max(bubbleHead.implicitWidth, bubbleBody.implicitWidth) + pad * 2)
                height: Math.max(bubbleIcon.height, bubbleHead.implicitHeight + bubbleBody.implicitHeight + 2) + pad * 2
                x: hourX + stripW / 24 + gap + width <= at.x + stripW ? hourX + stripW / 24 + gap : Math.max(0, hourX - gap - width)
                y: Math.max(0, Math.min(rowsBox.height - height, at.y + (stripH - height) / 2))
                radius: 4
                Kirigami.Theme.inherit: false
                Kirigami.Theme.colorSet: Kirigami.Theme.Window
                color: Qt.rgba(Kirigami.Theme.backgroundColor.r, Kirigami.Theme.backgroundColor.g, Kirigami.Theme.backgroundColor.b, 1)   // fully opaque, whatever the theme says
                border.color: Kirigami.Theme.highlightColor; border.width: 1
                Kirigami.Icon {
                    id: bubbleIcon
                    x: hourBubble.pad; y: hourBubble.pad
                    width: Kirigami.Units.iconSizes.medium; height: width
                    source: sky.iconFor(hourBubble.cell ? hourBubble.cell.icon : "cloud", hourBubble.cell ? hourBubble.cell.day : true)
                }
                PC3.Label { id: bubbleHead; x: bubbleIcon.x + bubbleIcon.width + Kirigami.Units.largeSpacing; y: hourBubble.pad; font.bold: true
                    font.pointSize: sky.pt
                            text: (hourBubble.day.name || "") + (hourBubble.line ? " \u00b7 " + hourBubble.line.split(" \u00b7 ")[0] : "") }
                PC3.Label { id: bubbleBody; x: bubbleHead.x; y: bubbleHead.y + bubbleHead.implicitHeight + 2; font.pointSize: sky.smallPt
                            text: hourBubble.line ? hourBubble.line.split(" \u00b7 ").slice(1).join("\n") : "no forecast for this hour" }
            }
            }
            PC3.Label { Layout.fillWidth: true; Layout.preferredWidth: scroll.availableWidth; wrapMode: Text.Wrap; opacity: 0.5; font.pointSize: sky.smallPt
                        text: "Each bar is the day, midnight to midnight: colour is the temperature hour by hour, the dark ends are night, blue hatching is rain (white, snow), the white line is now. Hover for the hour." }

            // sun and moon · tonight's sky, in an Item so the "?" bubble can be drawn over the block, beside its line
            Item {
                id: infoBox
                Layout.fillWidth: true
                implicitHeight: infoGrid.implicitHeight
            GridLayout {
                id: infoGrid
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                columns: 2
                columnSpacing: Kirigami.Units.largeSpacing * 2
                rowSpacing: 1
                readonly property var sun: sky.doc.sun || ({})
                readonly property var tonight: sky.doc.tonight || ({})
                PC3.Label { text: "Sun and moon"; font.bold: true; font.capitalization: Font.AllUppercase; font.letterSpacing: 0.5; font.pointSize: sky.smallPt; opacity: 0.6; Layout.topMargin: Kirigami.Units.smallSpacing }
                PC3.Label { text: "Tonight's sky"; font.bold: true; font.capitalization: Font.AllUppercase; font.letterSpacing: 0.5; font.pointSize: sky.smallPt; opacity: 0.6; Layout.topMargin: Kirigami.Units.smallSpacing }
                ColumnLayout {
                    Layout.alignment: Qt.AlignTop; Layout.fillWidth: true; spacing: 1
                    readonly property var sun: parent.sun
                    Repeater {
                        model: [["Sunrise", "sunrise"], ["Sunset", "sunset"], ["Day length", "day_length"], ["Dark for satellites", "dark", "dark"], ["Moon", "moon", "moon"], ["UV index", "uv", "uv"]]
                        RowLayout {
                            required property var modelData
                            visible: !!parent.sun[modelData[1]]
                            Layout.fillWidth: true
                            PC3.Label { text: modelData[0]; opacity: 0.6; font.pointSize: sky.smallPt }
                            Item { Layout.fillWidth: true }
                            PC3.Label { text: parent.parent.sun[modelData[1]] || ""; font.pointSize: sky.smallPt; horizontalAlignment: Text.AlignRight }
                            InfoButton { topic: modelData[2] || "" }
                        }
                    }
                }
                ColumnLayout {
                    Layout.alignment: Qt.AlignTop; Layout.fillWidth: true; spacing: 1
                    readonly property var tonight: parent.tonight
                    Repeater {
                        model: [["Cloud cover tonight", "cloud", "cloud"], ["Next visible pass", "pass", "pass"], ["Aurora", "kp", "kp"]]
                        RowLayout {
                            required property var modelData
                            visible: !!parent.tonight[modelData[1]]
                            Layout.fillWidth: true
                            PC3.Label { text: modelData[0]; opacity: 0.6; font.pointSize: sky.smallPt }
                            Item { Layout.fillWidth: true }
                            PC3.Label { text: parent.parent.tonight[modelData[1]] || ""; font.pointSize: sky.smallPt; horizontalAlignment: Text.AlignRight; wrapMode: Text.Wrap; Layout.maximumWidth: Kirigami.Units.gridUnit * 16 }
                            InfoButton { topic: modelData[2] || "" }
                        }
                    }
                }
            }
            }
        }
    }
}
