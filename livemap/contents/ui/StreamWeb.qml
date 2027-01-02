// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * The live stream as the desktop: a browser engine inside the wallpaper, loaded only while the widget's
 * stream.ini says a stream is on. The same tiny page as the widget's LiveWeb (YouTube's player wants a
 * referrer); muted, no controls, and the iframe takes no pointer so the desktop's own clicks are untouched.
 */
import QtQuick
import QtWebEngine

WebEngineView {
    id: web
    property string videoId: ""
    property string playlist: ""
    property bool fill: false                     // fill: the picture covers the screen, its top and bottom cropped on a wide one; fit: whole, letterboxed
    settings.playbackRequiresUserGesture: false
    settings.pluginsEnabled: false
    settings.javascriptCanOpenWindows: false
    settings.showScrollBars: false
    backgroundColor: "black"
    function show() {
        if (videoId === "") { loadHtml("<html><body style='background:#000'></body></html>", "https://livemap.local/"); return; }
        var src = "https://www.youtube-nocookie.com/embed/" + videoId + "?autoplay=1&mute=1&rel=0&modestbranding=1&playsinline=1&controls=0&iv_load_policy=3"
                + (playlist !== "" ? "&list=" + playlist : "");
        loadHtml("<!doctype html><html><head><meta name='referrer' content='origin'>"
                 + "<style>html,body{margin:0;height:100%;background:#000;overflow:hidden}iframe{border:0;pointer-events:none;"
                 + (fill ? "position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);width:max(100vw,177.78vh);height:max(100vh,56.25vw)" : "width:100%;height:100%")
                 + "}</style></head>"
                 + "<body><iframe src='" + src + "' allow='autoplay; encrypted-media' referrerpolicy='origin'></iframe></body></html>",
                 "https://livemap.local/");
    }
    onVideoIdChanged: show()
    onPlaylistChanged: show()
    onFillChanged: show()
    Component.onCompleted: show()
    onNewWindowRequested: function (request) { request.action = WebEngineNewWindowRequest.IgnoreRequest }
}
