#!/bin/sh
# Copyright (C) 2026 Arne Otto
# SPDX-License-Identifier: GPL-3.0-or-later
cd -- "$(dirname -- "$0")" || exit 1
if ! /usr/bin/python3 -c 'import gi; gi.require_version("Gtk","3.0"); from gi.repository import Gtk, GdkPixbuf, GLib' ; then
    printf '%s\n' 'Python 3 / GTK 3 fehlt oder ist defekt. / Python 3 / GTK 3 missing or broken.' 'Debian/Ubuntu: sudo apt install python3 python3-gi gir1.2-gtk-3.0' >&2
    exit 1
fi
exec /usr/bin/python3 heimdall.py "$@"
