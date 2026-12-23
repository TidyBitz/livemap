import QtQuick
import org.kde.plasma.components as PC3
import org.kde.kirigami as Kirigami

// Plasma's ComboBox sizes itself from a content item that sizes from the box, and the journal gets a
// "Binding loop detected for property implicitWidth" for every one at start. Setting implicitWidth here, from the
// widest entry measured once, replaces that binding and ends the loop. Used for every combo box in the widget.
PC3.ComboBox {
    id: box
    TextMetrics {
        id: widest
        font: box.font
        text: {
            var t = "", n = box.count;
            for (var i = 0; i < n; i++) { var s = box.textAt(i); if (s && s.length > t.length) t = s; }
            return t;
        }
    }
    implicitWidth: Math.ceil(widest.width) + leftPadding + rightPadding + Kirigami.Units.gridUnit * 2
}
