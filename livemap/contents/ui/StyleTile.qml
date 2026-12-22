// A style's tile in the settings: the same small map (Europe, the Mediterranean, North Africa, Arabia) drawn in
// the style's own colours, so the tiles compare like for like and never go stale. Flat styles get their ocean and
// land colours; the picture styles (Seasonal, Classic Blue Marble, Satellite today, Relief) get the classic Blue
// Marble that ships in the package, cropped to the same window, with a tint that tells them apart, until the
// helper has cut the same window from each one's own imagery (see styles.py make_tiles). Borders, one
// earthquake ring and a label in the style's colours on top of either.
import QtQuick
import "MiniMapData.js" as Geo

Item {
    id: tile
    property color ocean: "#1b2129"
    property color land: "#2e3946"
    property color border: "#8a9ab0"
    property color text: "#ffffff"
    property color quake: "#ff5500"
    property bool imagery: false              // the Blue Marble crop under the lines instead of flat colours
    property color tint: "transparent"        // over the picture: Relief sepia, Satellite blue, Seasonal snow
    property real tintOpacity: 0
    property string picture: ""               // a cut of the style's own imagery (the helper's `styles tiles`), path#mtime

    // the window the geometry was cut to: 25 W-65 E, 62 N-10 N; classic.jpg is the whole world, 2:1, the cut
    // pictures are that window already
    Image {
        anchors.fill: parent
        visible: tile.imagery
        source: !tile.imagery ? "" : tile.picture !== "" ? "file://" + tile.picture : Qt.resolvedUrl("../images/classic.jpg")
        sourceClipRect: tile.picture !== "" ? undefined : Qt.rect(5400 * 155 / 360, 2700 * 28 / 180, 5400 * 90 / 360, 2700 * 52 / 180)
        sourceSize: Qt.size(280, 162)
        fillMode: Image.Stretch
        asynchronous: true
        cache: true
    }
    Rectangle { anchors.fill: parent; visible: tile.imagery; color: tile.tint; opacity: tile.tintOpacity }

    Canvas {
        id: canvas
        anchors.fill: parent
        renderStrategy: Canvas.Cooperative
        onPaint: {
            var ctx = getContext("2d");
            var w = width, h = height;
            ctx.clearRect(0, 0, w, h);
            if (!tile.imagery) {
                ctx.fillStyle = tile.ocean;
                ctx.fillRect(0, 0, w, h);
            }
            ctx.lineWidth = 0.7;
            ctx.lineJoin = "round";
            ctx.strokeStyle = Qt.alpha(tile.border, tile.imagery ? 0.35 : 0.5);
            ctx.fillStyle = tile.land;
            for (var i = 0; i < Geo.rings.length; i++) {
                var r = Geo.rings[i];
                ctx.beginPath();
                ctx.moveTo(r[0][0] / 1000 * w, r[0][1] / 1000 * h);
                for (var j = 1; j < r.length; j++) ctx.lineTo(r[j][0] / 1000 * w, r[j][1] / 1000 * h);
                ctx.closePath();
                if (!tile.imagery) ctx.fill();
                ctx.stroke();
            }
            // one earthquake, off Crete, so the event colour shows
            var qx = (24.5 + 25) / 90 * w, qy = (62 - 34.8) / 52 * h, rr = Math.max(3, w * 0.035);
            ctx.strokeStyle = tile.quake; ctx.lineWidth = 1.2;
            ctx.beginPath(); ctx.arc(qx, qy, rr, 0, Math.PI * 2); ctx.stroke();
            ctx.fillStyle = tile.quake;
            ctx.beginPath(); ctx.arc(qx, qy, 1.3, 0, Math.PI * 2); ctx.fill();
        }
    }
    onOceanChanged: canvas.requestPaint()
    onLandChanged: canvas.requestPaint()
    onBorderChanged: canvas.requestPaint()
    onQuakeChanged: canvas.requestPaint()
    onImageryChanged: canvas.requestPaint()
    onWidthChanged: canvas.requestPaint()
    onHeightChanged: canvas.requestPaint()
}
