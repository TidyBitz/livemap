// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * The stream the Events widget put on the desktop (stream.ini): read the same way as focus.ini, a fresh
 * Settings object per read so QSettings does not hand back what it cached.
 */
import QtCore
Settings {
    property string stream: ""
}
