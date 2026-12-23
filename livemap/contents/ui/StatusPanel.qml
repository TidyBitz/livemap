/*
 * "Status" section of the settings page. It lives in its own file, loaded through
 * a Loader, so that if anything in here fails the rest of the settings still work.
 *
 * All the checking is done by  livemap-helper.py status  (files on disk, GeoIP
 * database age, live connections, and a real request to each online feed). The
 * helper also returns what the wallpaper itself wrote to the journal, which is
 * the quickest way to see why a layer is not drawing.
 */
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

ColumnLayout {
    id: panel
    spacing: Kirigami.Units.smallSpacing

    property string quakeFeed: "4.5_day"
    property string oceanFrom: ""        // the fallback image: its dark ocean is kept when the NASA maps are downloaded
    property var checks: []
    property string version: ""
    property string running: ""                   // what the desktop actually runs; differs from version after a Store update until the shell restarts
    property var logLines: []
    property bool busy: false
    property string problem: ""
    readonly property string helper: String(Qt.resolvedUrl("../helper/livemap-helper.py")).replace(/^file:\/\//, "")

    function run(args) {
        busy = true;
        problem = "";
        // the trailing shell comment makes every command line unique, so it always runs again
        exec.connectSource("python3 '" + helper + "' " + args + " # " + Date.now());
    }
    function check() { run("status --feed " + quakeFeed) }
    // What a section's "Download" button runs for a source that is not there yet: "" when there is nothing to download.
    readonly property var fetchFor: ({
        "Seasonal maps (NASA Blue Marble)": "maps", "City lights (NASA Black Marble)": "maps",
        "Hi-res seasonal maps (NASA Blue Marble, for regions)": "fetch-maps --hires",
        "Borders (Natural Earth)": "fetch-borders", "Plate boundaries (PB2002)": "fetch-borders",
        "GeoIP database (DB-IP)": "fetch-geoip", "Oil and gas infrastructure (BSEE, OpenStreetMap)": "fetch-infrastructure"
    })
    readonly property var fetchSize: ({ "maps": "about 35 MB", "fetch-maps --hires": "about 330 MB, several minutes", "fetch-borders": "about 12 MB", "fetch-geoip": "about 20 MB", "fetch-infrastructure": "a few MB, but several minutes - OpenStreetMap is slow" })
    function fetchCommand(name) {
        var c = fetchFor[name] || "";
        if (c === "maps") c = "fetch-maps" + (oceanFrom.charAt(0) === "/" ? " --ocean-from '" + oceanFrom.replace(/'/g, "'\\''") + "'" : "");
        return c;
    }
    // Update, since the data downloads by itself when a layer needs it; the 330 MB hi-res set stays a Download
    function fetchLabel(name) { var c = fetchFor[name] || ""; return c ? (c === "fetch-maps --hires" ? "Download (" : "Update (") + (fetchSize[c] || "") + ")" : ""; }
    // while the wallpaper is downloading something, look again every few seconds so the page fills in by itself
    // (and the Download / Update buttons wait for it: two fetchers of one file at once end in a spurious "failed")
    readonly property bool downloading: checks.some(function (c) { return c.state === "busy"; })
    Timer { interval: 5000; running: panel.downloading && !panel.busy; repeat: true; onTriggered: panel.check() }
    function report() {
        var out = ["Live World Map " + version + " status, " + new Date().toString()];
        for (var i = 0; i < checks.length; i++)
            out.push("[" + checks[i].state + "] " + checks[i].name + ": " + checks[i].detail);
        return out.concat(["", "Wallpaper log:"], logLines).join("\n");
    }

    Exec {
        id: exec
        onNewData: (source, data) => {
            disconnectSource(source);
            if (source.indexOf(" status ") < 0) { panel.check(); return; }      // an update finished: look again
            panel.busy = false;
            try {
                var r = JSON.parse(data.stdout);
                panel.checks = r.checks || [];
                panel.version = r.version || "";
                panel.running = r.running || "";
                panel.logLines = r.log || [];
            } catch (e) {
                panel.problem = "The helper did not answer properly: " + String(data.stderr || data.stdout).trim().split("\n").pop();
            }
        }
    }
    Component.onCompleted: check()

    QQC2.Label { visible: panel.version !== ""; text: "Live World Map " + panel.version + "  \u00b7  what changed: github.com/TidyBitz/livemap/blob/main/CHANGELOG.md"; opacity: 0.7 }
    Repeater {
        model: panel.checks
        RowLayout {
            id: line
            required property var modelData
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing
            Rectangle {
                Layout.alignment: Qt.AlignTop
                Layout.topMargin: Math.round(Kirigami.Units.gridUnit * 0.3)
                implicitWidth: Math.round(Kirigami.Units.gridUnit * 0.6); implicitHeight: implicitWidth; radius: implicitWidth / 2
                color: line.modelData.state === "ok" ? Kirigami.Theme.positiveTextColor
                     : line.modelData.state === "warn" ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.negativeTextColor
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 0
                QQC2.Label { text: line.modelData.name; font.bold: true }
                QQC2.Label {
                    Layout.fillWidth: true
                    text: line.modelData.detail
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    opacity: 0.8
                }
            }
        }
    }

    QQC2.Label {
        visible: panel.problem !== ""
        Layout.fillWidth: true
        text: panel.problem
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: Kirigami.Theme.negativeTextColor
    }

    QQC2.Button {
        text: "Download NASA maps and city lights (about 35 MB, takes a minute or two)"
        icon.name: "download"; enabled: !panel.busy && !panel.downloading
        onClicked: panel.run(panel.fetchCommand("Seasonal maps (NASA Blue Marble)"))
    }
    RowLayout {
        QQC2.Button { text: "Check again"; icon.name: "view-refresh"; enabled: !panel.busy && !panel.downloading; onClicked: panel.check() }
        QQC2.Button { text: "Update GeoIP database"; icon.name: "download"; enabled: !panel.busy && !panel.downloading; onClicked: panel.run("fetch-geoip") }
        QQC2.Button { text: "Forget connection history"; icon.name: "edit-clear-history"; enabled: !panel.busy && !panel.downloading; onClicked: panel.run("forget") }
        QQC2.Button { text: "Download border data"; icon.name: "download"; enabled: !panel.busy && !panel.downloading; onClicked: panel.run("fetch-borders") }
        QQC2.Button { text: "Stitch clouds now"; icon.name: "weather-clouds"; enabled: !panel.busy && !panel.downloading; onClicked: panel.run("clouds --force") }
        QQC2.Button {
            text: "Copy report"; icon.name: "edit-copy"; enabled: panel.checks.length > 0
            onClicked: { copier.text = panel.report(); copier.selectAll(); copier.copy(); }
        }
        QQC2.BusyIndicator { running: panel.busy; visible: panel.busy; implicitHeight: Kirigami.Units.gridUnit * 1.5; implicitWidth: implicitHeight }
    }

    QQC2.Label {
        visible: panel.busy
        text: "Working... downloads can take a few minutes. The dots above turn green when it is done."
        opacity: 0.8
    }

    QQC2.Label { text: "What the wallpaper reported in the last 3 hours:"; font.bold: true; topPadding: Kirigami.Units.gridUnit }
    QQC2.Label {
        Layout.fillWidth: true
        text: panel.logLines.join("\n")
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
        font.family: "monospace"
        font.pointSize: Math.max(7, Kirigami.Theme.defaultFont.pointSize - 1)
        opacity: 0.8
    }

    TextEdit { id: copier; visible: false }      // clipboard helper for "Copy report" (not named "clip": every Item has a clip property)
}
