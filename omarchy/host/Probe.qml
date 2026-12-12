// SPDX-License-Identifier: AGPL-3.0-or-later
// Synthetic guest test only. The production window has no screen capture code.
import QtQuick
Desk {
    id: shell
    Component.onCompleted: console.log("Initial pane", shell.selected)
    Timer {
        property int step: 0
        interval: 500
        repeat: true
        running: shell.live === 3
        onTriggered: {
            if (step < 3) shell.selectPane(step)
            else if (step === 3) { shell.width = 1200; shell.tile = true }
            else if (step === 5) {
                stop()
                shell.contentItem.grabToImage(result => {
                    if (result.saveToFile("tiles.png")) Qt.exit(0)
                })
            }
            step++
        }
    }
}
