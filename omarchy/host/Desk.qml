// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Window
import QtWayland.Compositor
import QtWayland.Compositor.XdgShell

Window {
    id: shell
    title: "Seymour Desk"
    width: 1500
    height: 880
    minimumWidth: 700
    minimumHeight: 480
    visible: true
    color: "#10121b"
    readonly property string prefix: Qt.application.arguments[Qt.application.arguments.length-1]
    readonly property var panes: [home, claude, codex]
    // The launcher puts the first requested client before the socket prefix.
    // Direct QML invocations with only a prefix keep Desk as the initial tab.
    property int selected: {
        const args = Qt.application.arguments
        const first = args[args.length - 2]
        return first === "claude" ? 1 : first === "codex" ? 2 : 0
    }
    property bool tile: false
    property bool leaving: false
    property int live: home.count + claude.count + codex.count

    function selectPane(i) {
        selected = i
        tile = false
        Qt.callLater(() => panes[i].activate())
    }
    onClosing: event => {
        if (live > 0) {
            event.accepted = false
            leaving = true
        }
    }
    property bool closingClients: false
    onLiveChanged: if (live === 0 && closingClients) Qt.quit()
    Shortcut { sequence: "Ctrl+1"; onActivated: shell.selectPane(0) }
    Shortcut { sequence: "Ctrl+2"; onActivated: shell.selectPane(1) }
    Shortcut { sequence: "Ctrl+3"; onActivated: shell.selectPane(2) }
    Shortcut { sequence: "Ctrl+4"; onActivated: shell.tile = !shell.tile }

    component Tab: Rectangle {
        id: tab
        property string caption
        property bool chosen: false
        signal picked()
        color: chosen ? "#282e40" : mouse.containsMouse ? "#1e2231" : "transparent"
        width: label.implicitWidth + 26
        height: 30
        radius: 6
        Text {
            id: label
            anchors.centerIn: parent
            text: tab.caption
            color: tab.chosen ? "#e6eaff" : "#b0bbd4"
            font.pixelSize: 13
            font.weight: Font.Medium
        }
        MouseArea {
            id: mouse
            hoverEnabled: true
            anchors.fill: parent
            onClicked: tab.picked()
        }
        Accessible.role: Accessible.Button
        Accessible.name: caption
        Accessible.onPressAction: picked()
    }
    Rectangle {
        anchors.top: parent.top
        width: parent.width
        height: 46
        color: "#10121b"
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: "#292f42" }
    }
    Row {
        id: bar
        x: 10
        y: 8
        spacing: 6
        Repeater {
            model: ["Desk", "Claude Desktop", "Codex"]
            Tab {
                required property int index
                required property string modelData
                caption: modelData
                chosen: !shell.tile && shell.selected === index
                onPicked: shell.selectPane(index)
            }
        }
        Tab { caption: "Side by side"; chosen: shell.tile; onPicked: shell.tile = !shell.tile }
    }
    Tab {
        anchors.right: parent.right
        anchors.rightMargin: 10
        y: 8
        caption: "Close…"
        onPicked: shell.close()
    }

    component Pane: Rectangle {
        id: pane
        required property int slot
        required property string label
        property int count: surfaces.count
        color: "#171a26"
        clip: true
        x: shell.tile ? Math.round(parent.width * slot / 3) : 0
        width: shell.tile ? Math.round(parent.width * (slot + 1) / 3) - x - 1 : parent.width
        height: parent.height
        visible: shell.tile || shell.selected === slot
        function activate() {
            if (clients.count) {
                let top = clients.itemAt(clients.count - 1)
                if (top && top.surface) {
                    top.forceActiveFocus()
                    top.takeFocus()
                }
            }
        }
        function requestClose() {
            for (let i = clients.count - 1; i >= 0; i--) {
                const child = clients.itemAt(i)
                if (child && child.shellSurface && child.shellSurface.toplevel)
                    child.shellSurface.toplevel.sendClose()
            }
        }
        Text {
            anchors.centerIn: parent
            width: parent.width - 32
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            color: "#b0bbd4"
            text: pane.label + " is waiting for a window.\nIf already running elsewhere, quit that app normally before starting Desk."
            visible: !clients.count
        }
        ListModel { id: surfaces }
        WaylandCompositor {
            id: server
            socketName: shell.prefix + "-" + pane.slot
            WaylandOutput {
                id: deskOutput
                window: shell
                sizeFollowsWindow: true
            }
            // Our strip frames Desk. Keep native title controls for the
            // other apps, including any extra windows they might create.
            XdgDecorationManagerV1 {
                preferredMode: pane.slot === 0 ? XdgToplevel.ServerSideDecoration : XdgToplevel.ClientSideDecoration
            }
            XdgShell {
                onToplevelCreated: (toplevel, xdgSurface) => {
                    surfaces.append({clientSurface: xdgSurface})
                    Qt.callLater(() => {
                        if (pane.visible) pane.activate()
                    })
                }
            }
        }
        Repeater {
            id: clients
            model: surfaces
            ShellSurfaceItem {
                id: item
                required property int index
                required property var clientSurface
                shellSurface: clientSurface
                output: deskOutput
                autoCreatePopupItems: true
                function fit() {
                    if (shellSurface && shellSurface.toplevel && pane.width > 0 && pane.height > 0)
                        shellSurface.toplevel.sendMaximized(Qt.size(pane.width, pane.height))
                }
                Component.onCompleted: fit()
                onSurfaceDestroyed: surfaces.remove(index)
                Connections {
                    target: pane
                    function onWidthChanged() { item.fit() }
                    function onHeightChanged() { item.fit() }
                }
            }
        }
    }
    Item {
        id: stage
        anchors.fill: parent
        anchors.topMargin: 46
        Pane { id: home; slot: 0; label: "Desk" }
        Pane { id: claude; slot: 1; label: "Claude Desktop" }
        Pane { id: codex; slot: 2; label: "Codex" }
    }
    Rectangle {
        visible: shell.leaving
        anchors.fill: parent
        color: "#cc10121b"
        MouseArea { anchors.fill: parent }
        Column {
            anchors.centerIn: parent
            spacing: 18
            Text { text: "Close the hosted windows? Save any work in each app first."; color: "#e6eaff" }
            Row {
                spacing: 10
                Tab { caption: "Keep working"; onPicked: shell.leaving = false }
                Tab {
                    caption: "Request close"
                    chosen: true
                    onPicked: {
                        shell.closingClients = true
                        for (const pane of shell.panes) pane.requestClose()
                        if (shell.live === 0) Qt.quit()
                        else shell.leaving = false
                    }
                }
            }
        }
    }
}
