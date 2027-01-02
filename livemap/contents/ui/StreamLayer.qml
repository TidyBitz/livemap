// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * A live stream on the desktop, put there from the Events widget's Live tab ("Put on the desktop").
 *
 * The widget writes stream.ini in the data folder: {"on": true, "videoId", "playlist", "title", "at"} while a
 * stream is on, {"on": false} when taken off. This layer reads the file every two seconds (one small read,
 * no process) and, while it says on and the stamp is fresh, covers the map with the stream - a browser
 * engine loaded only then, unloaded the moment it is off. Safety: the widget refreshes the stamp every ten
 * minutes while the stream is on, so a widget that crashed or was closed leaves the video at most 30 minutes;
 * the widget itself turns the stream off after four hours and on its own start, and nothing here is saved
 * in the settings. The caption, like every text on the desktop, is timed: it fades after half a minute.
 */
import QtQuick

Item {
    id: layer
    property string dataDir: ""
    readonly property real unit: Math.max(1, width / 1920)
    property var target: ({})
    readonly property bool fresh: !!target.at && (Date.now() / 1000 - Number(target.at)) < 30 * 60
    readonly property bool showing: !!target.on && String(target.videoId || "") !== "" && fresh
    readonly property string path: String(dataDir).replace(/^file:\/\//, "") + "/stream.ini"

    function read() {
        if (readComp.status !== Component.Ready) return;
        var s = readComp.createObject(layer, { location: "file://" + path });
        if (!s) return;
        var raw = s.stream; s.destroy();
        var doc = {};
        if (raw) { try { doc = JSON.parse(raw) } catch (e) { doc = {} } }
        if (JSON.stringify(doc) !== JSON.stringify(target)) target = doc;
    }
    Component { id: readComp; StreamRead {} }
    Timer { interval: layer.showing ? 5000 : 2000; running: layer.visible; repeat: true; triggeredOnStart: true; onTriggered: layer.read() }

    Rectangle { anchors.fill: parent; color: "black"; visible: layer.showing }
    Loader {
        id: web
        anchors.fill: parent
        active: layer.showing
        source: "StreamWeb.qml"
        onLoaded: { item.videoId = Qt.binding(function () { return String(layer.target.videoId || "") }); item.playlist = Qt.binding(function () { return String(layer.target.playlist || "") }); item.fill = Qt.binding(function () { return !!layer.target.fill }) }
        onStatusChanged: if (status === Loader.Error) console.warn("livemap stream: QtWebEngine's QML module is not installed (qt6-qtwebengine); the widget's stream cannot play on the desktop")
    }
    // the caption: what is playing and where it came from, for half a minute after it starts - at the top, centred,
    // where no stream keeps its own bar
    Rectangle {
        id: caption
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 28 * layer.unit }
        width: captionText.implicitWidth + 28 * layer.unit; height: captionText.implicitHeight + 16 * layer.unit
        radius: 6 * layer.unit
        color: "#b0000000"
        visible: opacity > 0
        opacity: layer.showing && captionTimer.running ? 0.95 : 0
        Behavior on opacity { NumberAnimation { duration: 600 } }
        Text {
            id: captionText
            anchors.centerIn: parent
            color: "white"; font.pixelSize: 15 * layer.unit
            text: "\u25cf LIVE \u00b7 " + String(layer.target.title || "") + " \u00b7 on the desktop from the Events widget"
        }
        Timer { id: captionTimer; interval: 30000 }
        Connections { target: layer; function onShowingChanged() { if (layer.showing) captionTimer.restart() } }
    }
}
