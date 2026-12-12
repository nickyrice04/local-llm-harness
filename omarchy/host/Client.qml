// SPDX-License-Identifier: AGPL-3.0-or-later
// No account, network or input capture. One solid color per real Wayland client.
import QtQuick
import QtQuick.Window
Window {
    id: client
    readonly property int n: Number(Qt.application.arguments[Qt.application.arguments.length - 1])
    width: 360
    height: 350
    color: ["#152439", "#ab7056", "#5f9ed0"][n]
    visible: true
    property bool seen: false
    onActiveChanged: if (active) {
        seen = true
        console.log("Client focus", n)
    }
    Rectangle { width: 32; height: 32; color: client.seen ? "#30e3ab" : "#ff0000" }
    onWidthChanged: console.log("Client width", n, width)
    Text { anchors.centerIn: parent; text: "Test client " + client.n; color: "white"; font.pixelSize: 22 }
}
