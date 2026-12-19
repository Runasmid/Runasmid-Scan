#!/usr/bin/python3
# Copyright (C) 2026 Arne Otto
# SPDX-License-Identifier: GPL-3.0-or-later
from runasmid_i18n import _, number
from runasmid_robust import clean_settings, scanimage_path
import fcntl
import sys, gi, subprocess, tempfile, os, threading, time, re, json, math
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runasmid_core import options, geometry as core_geometry, header, dpi_argument, edge_plan, crop_right, software_crop_required, crop_frame, paper_geometry, PAPER_FORMATS, supported_papers, ScanProgress
from pathlib import Path
from runasmid_devices import label as scanner_label_text, restore as restore_scanners, visible_devices, busy_error
gi.require_version('Gimp', '3.0')
gi.require_version('GimpUi', '3.0')
gi.require_version('Gtk', '3.0')
from gi.repository import Gimp, GimpUi, Gtk, Gio, GLib, GObject, Gdk, GdkPixbuf, Pango

VERSION = '2.0'
SUPPORT_URL = 'https://ko-fi.com/runasmid'
DEVELOPER_MODE = os.environ.get('RUNASMID_DEVELOPER_MODE') == '1'

class PaperGeometryError(ValueError):
    """An invalid ADF format or unsupported driver geometry."""

def scan_error(error):
    text = str(error).lower()
    if busy_error(error): return "busy"
    if "jammed" in text or "paper jam" in text: return "jam"
    if "out of documents" in text or str(error) == _("Keine Seiten eingelesen. Bitte Papier einlegen."): return "empty"
    if "cover open" in text or "cover is open" in text: return "cover"
    if "timed out" in text or str(error) == _("Zeitlimit beim Scannerzugriff überschritten."): return "timeout"
    if "error during device i/o" in text or "open of device" in text or str(error) == _("Scanner nicht mehr gefunden."): return "connection"
    return "unknown"

def scan_error_message(error):
    if isinstance(error, PaperGeometryError):
        return str(error)
    return {
        'busy': _('Der Scanner ist noch belegt. Bitte warten Sie kurz und versuchen Sie es erneut.'),
        'jam': _('Papierstau im Scanner. Bitte entfernen Sie das gestaute Papier.'),
        'empty': _('Keine Seiten eingelesen. Bitte Papier einlegen.'),
        'cover': _('Die Scannerabdeckung ist geöffnet. Bitte schließen Sie sie.'),
        'connection': _('Auf den Scanner konnte nicht zugegriffen werden. Bitte überprüfen Sie die Verbindung zum Scanner und versuchen Sie es erneut.'),
        'timeout': _('Zeitlimit beim Scannerzugriff überschritten.'),
        'unknown': _('Der Vorgang konnte nicht abgeschlossen werden. Bitte versuchen Sie es erneut. Technische Details stehen in der Terminalausgabe.'),
    }[scan_error(error)]

def detect_content(pixels, width, height, stride, channels, bed):
    # Local contrast against a coarse background, plus coherent dark ink.
    # Ignore the outer 3 mm of the scan bed and isolated specks.
    if width < 20 or height < 20 or channels < 3: return None
    gray = [bytearray((77*pixels[y*stride+x*channels]+150*pixels[y*stride+x*channels+1]+29*pixels[y*stride+x*channels+2]) >> 8 for x in range(width)) for y in range(height)]
    mx=max(2,round(3*width/bed[0])); my=max(2,round(3*height/bed[1]))
    tile=max(12,round(width*8/bed[0])); mask=[bytearray(width) for _ in range(height)]
    for y0 in range(my,height-my,tile):
        for x0 in range(mx,width-mx,tile):
            y1=min(height-my,y0+tile); x1=min(width-mx,x0+tile)
            sample=sorted(gray[y][x] for y in range(y0,y1,2) for x in range(x0,x1,2))
            bg=sample[int(.85*(len(sample)-1))]
            threshold=max(0,bg-22)
            for y in range(y0,y1):
                for x in range(x0,x1):
                    if gray[y][x] <= threshold: mask[y][x]=1
    # Connected components: keep thin lines and small glyphs, reject specks
    # and long straight paper-edge/shadow components.
    boxes=[]
    for y in range(my,height-my):
        for x in range(mx,width-mx):
            if not mask[y][x]: continue
            mask[y][x]=0; stack=[(x,y)]; a=c=x; b=d=y; count=0
            while stack:
                xx,yy=stack.pop(); count+=1
                a=min(a,xx); c=max(c,xx); b=min(b,yy); d=max(d,yy)
                for ny in range(max(my,yy-1),min(height-my,yy+2)):
                    for nx in range(max(mx,xx-1),min(width-mx,xx+2)):
                        if mask[ny][nx]: mask[ny][nx]=0; stack.append((nx,ny))
            if count<5: continue
            if (c-a>width*.65 and d-b<max(3,height*.008)) or (d-b>height*.65 and c-a<max(3,width*.008)):
                # Horizontal staff lines can be long; reject only near bed edges.
                if a<mx+width*.025 or b<my+height*.025 or c>width-mx-width*.025 or d>height-my-height*.025: continue
            # Reject isolated small marks unless supported by nearby ink.
            boxes.append((a,b,c,d,count))
    if not boxes: return None
    sx=width/bed[0]; sy=height/bed[1]
    # A meaningful isolated mark must span at least 3 mm and contain
    # enough ink; small glyphs survive when clustered with other marks.
    strong=[v for v in boxes if max((v[2]-v[0]+1)/sx,(v[3]-v[1]+1)/sy)>=3 and v[4]>=max(8,round(sx*sy*.35))]
    nearx=round(8*sx); neary=round(8*sy)
    def nearby(v,w):
        return v is not w and max(v[0]-w[2],w[0]-v[2],0)<=nearx and max(v[1]-w[3],w[1]-v[3],0)<=neary
    # Spatial bins avoid quadratic comparisons across a whole page.
    bins={}
    for v in boxes:
        for yy in range(v[1]//max(1,neary),v[3]//max(1,neary)+1):
            for xx in range(v[0]//max(1,nearx),v[2]//max(1,nearx)+1):
                bins.setdefault((xx,yy),[]).append(v)
    strong_ids={id(v) for v in strong}
    kept=[]
    for v in boxes:
        if id(v) in strong_ids:
            kept.append(v); continue
        neighbors={}
        for yy in range(max(0,v[1]-neary)//max(1,neary),(v[3]+neary)//max(1,neary)+1):
            for xx in range(max(0,v[0]-nearx)//max(1,nearx),(v[2]+nearx)//max(1,nearx)+1):
                for w in bins.get((xx,yy),()):
                    if nearby(v,w): neighbors[id(w)]=w
        if any(k in strong_ids for k in neighbors) or len(neighbors)>=2: kept.append(v)
    boxes=kept
    if not boxes: return None
    px=2/bed[0]; py=2/bed[1]
    return [max(0,min(v[0] for v in boxes)/width-px),max(0,min(v[1] for v in boxes)/height-py),min(1,(max(v[2] for v in boxes)+1)/width+px),min(1,(max(v[3] for v in boxes)+1)/height+py)]

class ScannerPicker(Gtk.MenuButton):
    __gsignals__ = {'changed': (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self):
        super().__init__()
        self.rows = []
        self.active = -1
        self.set_size_request(240, -1)
        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.caption = Gtk.Label(label=_('Scanner wählen'), xalign=0)
        self.caption.set_ellipsize(Pango.EllipsizeMode.END)
        self.caption.set_max_width_chars(24)
        content.pack_start(self.caption, True, True, 0)
        content.pack_end(Gtk.Image.new_from_icon_name('pan-down-symbolic', Gtk.IconSize.MENU), False, False, 0)
        self.add(content)
        self.set_direction(Gtk.ArrowType.DOWN)
        self.popup = Gtk.Popover.new(self)
        self.popup.set_position(Gtk.PositionType.BOTTOM)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.set_propagate_natural_width(True)
        scroll.set_max_content_width(760)
        scroll.set_min_content_width(300)
        scroll.set_max_content_height(260)
        scroll.set_propagate_natural_height(True)
        self.items = Gtk.ListBox()
        self.items.connect('row-activated', self.choose)
        scroll.add(self.items)
        self.popup.add(scroll)
        self.set_popover(self.popup)
        self.popup.connect('show', lambda *_: self.items.show_all())
        scroll.show_all()

    def choose(self, widget, row):
        self.popup.popdown()
        self.set_active(row.get_index())

    def append(self, key, title):
        self.rows.append((title, key))
        label = Gtk.Label(label=title, xalign=0)
        label.set_line_wrap(False)
        label.set_single_line_mode(True)
        label.set_tooltip_text(title)
        label.set_margin_start(8); label.set_margin_end(8)
        label.set_margin_top(5); label.set_margin_bottom(5)
        self.items.add(label)
        label.show()
        label.get_parent().show()

    def remove_all(self):
        for row in self.items.get_children(): self.items.remove(row)
        self.rows.clear()
        self.set_active(-1)

    def get_model(self): return self.rows
    def get_active_id(self):
        return self.rows[self.active][1] if 0 <= self.active < len(self.rows) else None

    def set_active_id(self, key):
        for i, (_, value) in enumerate(self.rows):
            if key == value:
                self.set_active(i)
                return True
        return False

    def set_active(self, index):
        old = self.active
        self.active = index if 0 <= index < len(self.rows) else -1
        title = self.rows[self.active][0] if self.active >= 0 else _('Scanner wählen')
        self.caption.set_text(title)
        self.set_tooltip_text(title)
        self.items.select_row(self.items.get_row_at_index(self.active) if self.active >= 0 else None)
        if old != self.active: self.emit('changed')

class Scannen(Gimp.PlugIn):
    def do_query_procedures(self):
        return ['python-fu-runasmid-dev']

    def do_create_procedure(self, name):
        p = Gimp.Procedure.new(self, name, Gimp.PDBProcType.PLUGIN, self.run, None)
        p.set_menu_label(_('Scannen …'))
        p.add_enum_argument('run-mode', 'Run mode', 'Execution mode', Gimp.RunMode, Gimp.RunMode.INTERACTIVE, GObject.ParamFlags.READWRITE)
        p.add_menu_path('<Image>/File/[Open]')
        p.set_documentation(_('Dokument einscannen'), _('Scan über SANE als neues Bild öffnen'), name)
        p.set_attribution('Rúnasmid', 'Rúnasmid', '2026')
        return p

    def run(self, procedure, config, run_data):
        lock = open(os.path.join(GLib.get_user_runtime_dir(), 'runasmid-dev.lock'), 'a')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            Gimp.message(_('Das Scannerfenster ist bereits geöffnet.'))
            return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, GLib.Error())
        GimpUi.init('python-fu-runasmid-dev')
        dialog = Gtk.Dialog(title='RÚNASMID Scan '+VERSION)
        dialog.set_keep_above(False)
        response_buttons = {}
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        footer.set_homogeneous(True)
        for label, response in [(_('Vorschau'), 101), (_('Scannen und öffnen'), Gtk.ResponseType.OK), (_('Abbrechen'), Gtk.ResponseType.CANCEL)]:
            button = Gtk.Button(label=label)
            button.connect('clicked', lambda widget, r=response: dialog.response(r))
            footer.pack_start(button, True, True, 0)
            response_buttons[response] = button
        def response_sensitive(response, value):
            response_buttons[response].set_sensitive(value)
        native_actions = dialog.get_action_area()
        native_actions.set_no_show_all(True)
        native_actions.hide()
        grid = Gtk.Grid(row_spacing=8, margin=0)
        fields = Gtk.Grid(column_spacing=16, row_spacing=8)
        fields.set_hexpand(True)
        grid.attach(fields, 0, 0, 1, 1)
        dialog.set_resizable(True)
        layout = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, margin=8)
        dialog.get_content_area().pack_start(layout, True, True, 0)
        layout.set_margin_bottom(12)
        grid.set_margin_start(0)
        grid.set_margin_end(0)
        grid.set_margin_top(0)
        grid.set_margin_bottom(0)
        grid.set_valign(Gtk.Align.START)
        grid.set_hexpand(False)
        grid.set_halign(Gtk.Align.START)
        layout.set_direction(Gtk.TextDirection.LTR)
        panel_scroll = Gtk.ScrolledWindow()
        panel_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        panel_scroll.set_propagate_natural_width(True)
        panel_scroll.set_propagate_natural_height(False)
        panel_scroll.set_min_content_height(180)
        panel_scroll.add(grid)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        left.pack_start(panel_scroll, True, True, 0)
        layout.pack_start(left, False, False, 0)
        def combo(row, label, values, active):
            c = Gtk.ComboBoxText()
            for renderer in c.get_cells():
                renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
                renderer.set_property("max-width-chars", 15)
            for key, title in values:
                c.append(key, title)
            c.set_active_id(active)
            fields.attach(Gtk.Label(label=label, xalign=0), 0, row, 1, 1)
            c.set_hexpand(True)
            c.set_halign(Gtk.Align.FILL)
            fields.attach(c, 1, row, 1, 1)
            return c
        dpi = combo(3, _('Auflösung'), [(str(n), str(n)+' dpi') for n in (100,200,300,600)], '300')
        mode = combo(4, _('Farbmodus'), [('Color',_('Farbe')),('Gray',_('Graustufen')),('BW',_('Schwarzweiß'))], 'Gray')
        source = combo(5, _('Scanquelle'), [('Flatbed',_('Flachbett')),('ADF',_('Dokumenteneinzug'))], 'Flatbed')
        paper = combo(6, _('Papierformat'), [(k,_(k)) for k in PAPER_FORMATS], 'DIN A4')
        paper.set_sensitive(False)
        custom_paper = [210.,297.]
        paper_limits = {}
        paper_updating = [False]
        def update_papers():
            limits = paper_limits.get(source.get_active_id())
            allowed = supported_papers(limits)
            previous = paper.get_active_id()
            paper_updating[0] = True
            try:
                paper.remove_all()
                for name in allowed: paper.append(name, _(name))
                if previous == 'Benutzerdefiniert' and limits and any(v>m for v,m in zip(custom_paper,limits)):
                    previous = None
                paper.set_active_id(previous if previous in allowed else 'Maximaler Scanbereich')
            finally: paper_updating[0] = False
        def edit_paper(*unused):
            if paper_updating[0] or paper.get_active_id() != 'Benutzerdefiniert': return
            d = Gtk.Dialog(title=_('Papierabmessungen'), transient_for=dialog, modal=True)
            d.add_button(_('Abbrechen'), Gtk.ResponseType.CANCEL); d.add_button('OK', Gtk.ResponseType.OK)
            spins = []
            for title, value, maximum in zip((_('Breite (mm)'),_('Höhe (mm)')), custom_paper, paper_limits.get(source.get_active_id()) or (2000,2000)):
                row = Gtk.Box(spacing=8); row.pack_start(Gtk.Label(label=title),True,True,0)
                spin = Gtk.SpinButton.new_with_range(min(1,maximum), maximum, .1); spin.set_value(value); spins.append(spin)
                row.pack_start(spin,False,False,0); d.get_content_area().pack_start(row,False,False,6)
            d.show_all()
            if d.run() == Gtk.ResponseType.OK: custom_paper[:] = [v.get_value() for v in spins]
            else: paper.set_active_id('DIN A4' if 'DIN A4' in supported_papers(paper_limits.get(source.get_active_id())) else 'Maximaler Scanbereich')
            d.destroy()
        paper.connect('changed', edit_paper)
        device_box = ScannerPicker()
        fields.attach(Gtk.Label(label='Scanner', xalign=0), 0, 0, 1, 1)
        fields.attach(device_box, 0, 1, 2, 1)
        refresh_devices = Gtk.Button(label=_('Scanner suchen'))
        scanner_label = fields.get_child_at(0, 0)
        fields.remove(scanner_label)
        label_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        label_row.pack_start(scanner_label, True, True, 0)
        spinner = Gtk.Spinner()
        spinner.set_size_request(20, 20)
        label_row.pack_end(spinner, False, False, 0)
        fields.attach(label_row, 0, 0, 1, 1)
        calibrate_button = Gtk.Button(label=_('Kalibrieren …'))
        calibrate_button.set_sensitive(False)
        device_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        device_actions.set_homogeneous(True)
        device_actions.pack_start(refresh_devices, True, True, 0)
        device_actions.pack_start(calibrate_button, True, True, 0)
        fields.attach(device_actions, 0, 2, 2, 1)
        def section_line():
            line = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
            line.set_margin_top(5)
            line.set_margin_bottom(5)
            line.get_style_context().add_class('runasmid-section')
            return line
        bed = [215.9, 296.926]
        preview = Gtk.DrawingArea()
        preview.set_size_request(240, 330)
        preview.set_can_focus(True)
        preview.set_hexpand(True)
        preview.set_halign(Gtk.Align.FILL)
        preview.set_direction(Gtk.TextDirection.LTR)
        preview.set_vexpand(True)
        # Allocate the page and footer from one independent rectangle. No margin
        # changes, timers or overlay over the controls during resize.
        class PageColumn(Gtk.Box):
            def do_size_allocate(self, allocation):
                Gtk.Box.do_size_allocate(self, allocation)
                gap = 16
                fh = footer.get_preferred_height()[1]
                ratio = bed[0] / bed[1]
                pw = max(1, min(allocation.width, int(max(1, allocation.height-fh-gap)*ratio)))
                ph = max(1, min(max(1, allocation.height-fh-gap), int(pw/ratio)))
                fw = min(allocation.width, max(pw, footer.get_preferred_width()[0]))
                def place(widget, x, y, w, h):
                    rect = Gdk.Rectangle()
                    rect.x, rect.y, rect.width, rect.height = x, y, max(1,w), max(1,h)
                    widget.size_allocate(rect)
                place(preview, allocation.x, allocation.y, pw, ph)
                place(footer, allocation.x + max(0,pw-fw), allocation.y+ph+gap, fw, fh)
        right = PageColumn(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        right.pack_start(preview, True, True, 0)
        right.pack_start(footer, False, False, 0)
        layout.pack_start(right, True, True, 0)
        def show_help(*unused):
            help_dialog = Gtk.Dialog(title=_('Rúnasmid – Hilfe und Bedienung'), transient_for=dialog, modal=True)
            help_dialog.add_button(_('Schließen'), Gtk.ResponseType.CLOSE)
            help_dialog.set_default_size(580, 460)
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            label = Gtk.Label(xalign=0, yalign=0)
            label.set_line_wrap(True)
            label.set_margin_start(18); label.set_margin_end(18)
            label.set_margin_top(16); label.set_margin_bottom(16)
            markup = (_('<span size="large" weight="bold">Scanner</span>\n\n• <b>Scanner</b>\n   Gewünschtes Gerät auswählen. Die Liste bleibt gespeichert.\n\n• <b>Scanner suchen</b>\n   Geräteliste manuell aktualisieren.\n\n• <b>Kalibrieren</b>\n   Horizontale und vertikale Lage des Flachbett-Scanbereichs korrigieren, wenn Scan und Auswahlrahmen nicht übereinstimmen. Mit der Checkbox im Kalibrierungsfenster und Speichern werden die aktuellen Werte als Standardwerte für dieses Gerät hinterlegt. Zurücksetzen lädt diese; ohne eigene Standardwerte gelten die Programmvorgaben.\n\n• <b>Auflösung</b>\n   Detailgrad in dpi wählen.\n\n• <b>Farbmodus</b>\n   Farbe, Graustufen oder Schwarzweiß wählen.\n\n• <b>Scanquelle</b>\n   Flachbett oder Dokumenteneinzug wählen, sofern vom Scanner unterstützt. Beim Dokumenteneinzug steht keine Vorschau zur Verfügung. Der Auswahlrahmen wird nicht verwendet; die Scanfläche bestimmt das Papierformat. Alle Seiten werden automatisch als nummerierte Ebenen geöffnet; die erste Seite liegt oben.\n\n• <b>Papierformat</b>\n   Beim Dokumenteneinzug das passende Papierformat oder den maximalen Scanbereich wählen. Bei Benutzerdefiniert Breite und Höhe in Millimetern eingeben. Vor dem Scan werden die Maße mit dem vom Treiber gemeldeten zulässigen Scanbereich verglichen und ggf. an dessen Schrittweiten angepasst. Bei unzulässigen Maßen erscheint eine Fehlermeldung. Die tatsächliche Größe des eingelegten Papiers wird nicht erkannt. Beim Flachbett ist dieses Feld deaktiviert; der Auswahlrahmen bestimmt den Scanbereich.\n\n<span size="large" weight="bold">Bildkorrekturen</span>\n\n• <b>Helligkeit / Kontrast</b>\n   Helligkeit und Tonwertunterschiede einstellen.\n\n• <b>Gamma</b>\n   Mittlere Tonwerte verändern.\n\n• <b>Schwarzpunkt / Weißpunkt</b>\n   Dunkle und helle Tonwertgrenzen festlegen.\n\n• <b>SW-Schwelle</b>\n   Grenzwert für Schwarzweiß; nur in diesem Modus aktiv.\n\n• <b>Speichern</b>\n   Scanparameter und Bildkorrekturen als gerätebezogene Vorgaben sichern.\n\n• <b>Laden</b>\n   Gespeicherte Vorgaben wiederherstellen.\n\n• <b>Zurücksetzen</b>\n   Nur die Bildkorrekturen auf ihre Ausgangswerte zurücksetzen.\n\n<span size="large" weight="bold">Auswahl</span>\n\n• <b>Maus</b>\n   Kanten und Ecken ziehen; innen den Rahmen verschieben. Nur mit Strg + linker Maustaste und Ziehen eine neue Auswahl erstellen. Ein Klick außerhalb des Rahmens verändert ihn nicht.\n\n• <b>RollOver und Pfeiltasten</b>\n   Hervorgehobene Kante oder Ecke feinjustieren. Ohne aktive Kante den ganzen Rahmen verschieben.\n\n• <b>Umschalt + Pfeiltasten</b>\n   Zehn statt eines rechnerischen Scanpixels bewegen.\n\n• <b>Speichern</b>\n   Aktuellen Auswahlrahmen sichern.\n\n• <b>Laden</b>\n   Gespeicherten Auswahlrahmen wiederherstellen.\n\n• <b>Zurücksetzen</b>\n   Gesamte Scanfläche auswählen.\n\n• <b>Automatisch auswählen</b>\n   Nach einem Vorschau-Scan den Rahmen an den erkannten Bildinhalt anpassen, nicht an die Papierkanten. Ein Sicherheitsrand von etwa 2 mm wird hinzugefügt. Wird kein Inhalt erkannt, wird der Rahmen auf die gesamte Scanfläche zurückgesetzt.\n\n• <b>Nach jedem Vorschau-Scan automatisch auswählen</b>\n   Die Inhaltserkennung nach jeder neuen Vorschau automatisch ausführen. Wird kein Inhalt erkannt, wird der Rahmen auf die gesamte Scanfläche zurückgesetzt. Die Option wird gespeichert. Der Rahmen kann anschließend weiterhin manuell angepasst werden.\n\n<span size="large" weight="bold">Scannen</span>\n\n• <b>Vorschau</b>\n   Flachbett einlesen und Ausschnitt wählen.\n\n• <b>Scannen und öffnen</b>\n   Gewählten Bereich in GIMP übernehmen.\n\n• <b>Abbrechen</b>\n   Scannerfenster schließen.'))
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=18)
            for item in markup.split('\n\n'):
                if item.startswith('• '):
                    row = Gtk.Box(spacing=8)
                    bullet = Gtk.Label(label='•', yalign=0)
                    row.pack_start(bullet, False, False, 0)
                    body = Gtk.Label(xalign=0, yalign=0); body.set_line_wrap(True)
                    body.set_markup(item[2:].replace('\n   ', '\n'))
                    row.pack_start(body, True, True, 0); content.pack_start(row, False, False, 0)
                else:
                    heading = Gtk.Label(xalign=0); heading.set_markup(item); content.pack_start(heading,False,False,0)
            scroll.add(content)
            help_dialog.get_content_area().pack_start(scroll, True, True, 0)
            help_dialog.show_all()
            try: help_dialog.run()
            finally: help_dialog.destroy()
        # Branding only; preserve the tested scanner and window behaviour.
        brand = Gtk.Button()
        brand.set_relief(Gtk.ReliefStyle.NONE)
        brand.get_style_context().add_class('runasmid-brand')
        brand.set_tooltip_text(_('Über Rúnasmid Scan %s') % VERSION)
        brand_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        logo_path = Path(__file__).with_name('runasmid.svg')
        def brand_pixbuf(widget, width, height):
            fg = widget.get_style_context().get_color(Gtk.StateFlags.NORMAL)
            luminance = .2126 * fg.red + .7152 * fg.green + .0722 * fg.blue
            highlighted = bool(widget.get_state_flags() & (Gtk.StateFlags.PRELIGHT | Gtk.StateFlags.FOCUSED)) and widget.is_sensitive()
            color = ('#d2edff' if luminance > .5 else '#17658f') if highlighted else ('#a9c5d5' if luminance > .5 else '#34596e')
            svg = logo_path.read_text(encoding='utf-8').replace('BRAND_COLOR', color).replace('BRAND_VERSION', VERSION)
            loader = GdkPixbuf.PixbufLoader.new_with_type('svg')
            loader.set_size(width, height)
            loader.write(svg.encode('utf-8'))
            loader.close()
            return loader.get_pixbuf()
        brand_image = Gtk.Image()
        brand_box.pack_start(brand_image, False, False, 0)
        brand.add(brand_box)
        def refresh_brand(*unused):
            try:
                brand_image.set_from_pixbuf(brand_pixbuf(brand, 236, 48))
            except (OSError, GLib.Error):
                brand_image.set_from_icon_name('image-missing', Gtk.IconSize.BUTTON)
        brand.connect('style-updated', refresh_brand)
        brand.connect('state-flags-changed', refresh_brand)
        brand.connect('realize', refresh_brand)
        refresh_brand()
        def open_support(*unused):
            try:
                context = dialog.get_display().get_app_launch_context()
                if Gio.AppInfo.launch_default_for_uri(SUPPORT_URL, context):
                    return
            except GLib.Error as exc:
                print('RÚNASMID support link:', exc, file=sys.stderr)
            error = Gtk.MessageDialog(
                transient_for=dialog, modal=True,
                message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.CLOSE,
                text=_('Die Unterstützungsseite konnte nicht im Browser geöffnet werden.'))
            error.format_secondary_text(SUPPORT_URL)
            try:
                error.run()
            finally:
                error.destroy()


        def show_about(*unused):
            about = Gtk.Dialog(title=_('Über Rúnasmid Scan %s') % VERSION, transient_for=dialog, modal=True)
            about.add_button(_('Schließen'), Gtk.ResponseType.CLOSE)
            area = about.get_content_area()
            area.set_border_width(12)
            area.set_spacing(8)
            fg = brand.get_style_context().get_color(Gtk.StateFlags.NORMAL)
            dark = (.2126 * fg.red + .7152 * fg.green + .0722 * fg.blue) > .5
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(logo_path.with_name('brand-dark.png' if dark else 'brand-light.png')), 300, 530, True)
                overlay = Gtk.Overlay()
                overlay.set_halign(Gtk.Align.CENTER)
                overlay.add(Gtk.Image.new_from_pixbuf(pixbuf))
                version = Gtk.Label()
                version.set_halign(Gtk.Align.CENTER)
                version.set_valign(Gtk.Align.START)
                version.set_margin_top(295)
                color = '#e5e9ef' if dark else '#172b38'
                version.set_markup('<span font_desc="Serif 12" foreground="'+color+'">Version '+GLib.markup_escape_text(VERSION)+'</span>')
                overlay.add_overlay(version)
                overlay.set_overlay_pass_through(version, True)
                area.pack_start(overlay, False, False, 0)
            except (OSError, GLib.Error):
                area.pack_start(Gtk.Label(label='RÚNASMID Scan '+VERSION), False, False, 0)
            comments = Gtk.Label(label=_('Forged in Code.\nSchlank. Komfortabel. Funktional.\nGIMP 3 · SANE').split('\n', 1)[-1])
            comments.set_justify(Gtk.Justification.CENTER)
            area.pack_start(comments, False, False, 0)
            legal = Gtk.Label(label='© 2026 Arne Otto · RÚNASMID\ndevelopment@runasmid.de')
            legal.set_justify(Gtk.Justification.CENTER)
            legal.set_selectable(True)
            area.pack_start(legal, False, False, 0)
            license_link = Gtk.LinkButton.new_with_label('https://www.gnu.org/licenses/gpl-3.0.html', 'GPL-3.0-or-later')
            license_link.set_halign(Gtk.Align.CENTER)
            area.pack_start(license_link, False, False, 0)
            about.show_all()
            try:
                about.run()
            finally:
                about.destroy()
        brand.connect('clicked', show_about)
        brand.set_halign(Gtk.Align.START)
        left.pack_end(brand, False, False, 0)
        controls = {}
        value_labels = {}
        def slider(row, key, label, low, high, default, step, digits=0):
            scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, low, high, step)
            scale.set_digits(digits)
            scale.set_value(default)
            scale.set_draw_value(False)
            scale.set_size_request(80, -1)
            scale.set_hexpand(True)
            scale.set_halign(Gtk.Align.FILL)
            fields.attach(Gtk.Label(label=label, xalign=0), 0, row+2, 1, 1)
            value = Gtk.Label(xalign=1)
            value.set_width_chars(4)
            value.set_halign(Gtk.Align.END)
            def update_value(widget):
                value.set_text(number(widget.get_value(), digits))
            scale.connect('value-changed', update_value)
            update_value(scale)
            value_labels[key] = value
            slider_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
            slider_box.pack_start(scale, True, True, 0)
            slider_box.pack_end(value, False, False, 0)
            fields.attach(slider_box, 1, row+2, 1, 1)
            controls[key] = (scale, default)
        slider(5, 'brightness', _('Helligkeit'), -100, 100, 0, 1)
        slider(6, 'contrast', _('Kontrast'), -100, 100, 0, 1)
        slider(7, 'gamma', 'Gamma', .1, 4, 1, .05, 2)
        slider(8, 'shadow', _('Schwarzpunkt'), 0, 99, 0, 1)
        slider(9, 'highlight', _('Weißpunkt'), 1, 100, 100, 1)
        slider(10, 'threshold', _('SW-Schwelle'), 0, 255, 128, 1)
        threshold_scale = controls['threshold'][0]
        threshold_label = fields.get_child_at(0, 12)
        # Keep the longest label width and the threshold row permanently reserved.
        threshold_label.show()
        label_width = max(fields.get_child_at(0, row).get_preferred_width()[1] for row in range(3, 13))
        for row in range(3, 13):
            fields.get_child_at(0, row).set_size_request(label_width, -1)
        def update_threshold(*unused):
            enabled = mode.get_active_id() == 'BW'
            for widget in (threshold_label, threshold_scale, value_labels['threshold']):
                widget.set_sensitive(enabled)
        mode.connect('changed', update_threshold)
        update_threshold()
        fields.insert_row(7)
        fields.attach(section_line(), 0, 7, 2, 1)
        fields.insert_row(8)
        fields.attach(Gtk.Label(label=_('Bildkorrekturen'), xalign=0), 0, 8, 2, 1)
        restore = Gtk.Button(label=_('Zurücksetzen'))
        def restore_values(*unused):
            for scale, default in controls.values():
                scale.set_value(default)
        restore.connect('clicked', restore_values)
        def corrections():
            values = {key: scale.get_value() for key, (scale, default) in controls.items()}
            if values['shadow'] >= values['highlight']:
                raise ValueError(_('Der Schwarzpunkt muss kleiner als der Weißpunkt sein.'))
            return values

        settings_path = str(Path(__file__).with_name('settings.json'))
        factory = {'dpi':'300', 'mode':'Gray', 'source':'Flatbed',
                   **{key: default for key, (scale, default) in controls.items()}}
        def combo_ids(widget):
            return [row[1] for row in widget.get_model()]
        def validated(data):
            result = factory.copy()
            for key, widget in [('dpi',dpi),('mode',mode),('source',source)]:
                ids=combo_ids(widget)
                if ids and result[key] not in ids: result[key]=ids[0]
            if not isinstance(data, dict): return result
            for key, choices in {'dpi':combo_ids(dpi), 'mode':combo_ids(mode), 'source':combo_ids(source)}.items():
                if data.get(key) in choices: result[key] = data[key]
            for key, (scale, default) in controls.items():
                value = data.get(key)
                adj = scale.get_adjustment()
                if type(value) in (int,float) and adj.get_lower() <= value <= adj.get_upper() and math.isfinite(value):
                    result[key] = value
            if result['shadow'] >= result['highlight']:
                result['shadow'], result['highlight'] = 0, 100
            return result
        saved = {}
        try:
            with open(settings_path, encoding='utf-8') as f:
                data = json.load(f)
            saved = clean_settings(data)
        except (OSError, ValueError): pass
        active_profile = [None]
        profiles = saved.get('device_profiles', {})
        if not isinstance(profiles, dict): profiles = {}
        def profile():
            return profiles.setdefault(active_profile[0], {}) if active_profile[0] else {}
        def remember_profile():
            if active_profile[0]:
                profile().update(last=snapshot(), last_frame=selection[:])
        def snapshot():
            return {'dpi':dpi.get_active_id(), 'mode':mode.get_active_id(),
                    'source':source.get_active_id(), **corrections()}
        def save_settings(key, extra=None):
            try:
                updated = dict(saved)
                if key is not None:
                    if active_profile[0]: profile()[key] = snapshot()
                    else: updated[key] = snapshot()
                if extra:
                    for k,v in extra.items():
                        if active_profile[0] and k in ('saved_frame','last_frame'): profile()[k]=v
                        else: updated[k]=v
                updated['device_profiles'] = profiles
                with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=os.path.dirname(settings_path), delete=False) as f:
                    temp = f.name
                    try:
                        json.dump(updated, f, ensure_ascii=False, indent=2)
                    except Exception:
                        os.unlink(temp); raise
                try: os.replace(temp, settings_path)
                finally:
                    if os.path.exists(temp): os.unlink(temp)
                saved.update(updated)
                return True
            except (OSError, ValueError) as exc:
                print('RÚNASMID settings error:', repr(exc), file=sys.stderr)
                Gimp.message(_('Einstellungen konnten nicht gespeichert werden.'))
                return False
        def load_settings(data):
            values = validated(data)
            dpi.set_active_id(values['dpi']); mode.set_active_id(values['mode']); source.set_active_id(values['source'])
            controls['highlight'][0].set_value(100)
            controls['shadow'][0].set_value(0)
            for key, (scale, default) in controls.items(): scale.set_value(values[key])
        actions = Gtk.Grid(column_spacing=0, row_spacing=8, column_homogeneous=True)
        actions.set_hexpand(True)
        actions.set_halign(Gtk.Align.FILL)
        grid.attach(actions, 0, 2, 1, 1)
        def settings_button(label, callback, row, column=0):
            button = Gtk.Button(label=label)
            button.connect('clicked', callback)
            actions.attach(button, column, row, 1, 1)
            return button
        def store_default(*unused):
            if save_settings('default'): status.set_text(_('Standard gespeichert.'))
        settings_button(_('Speichern'), store_default, 0)
        settings_button(_('Laden'), lambda *a: load_settings(profile().get('default')), 1)
        actions.attach(section_line(), 0, 2, 1, 1)
        actions.insert_row(2)
        actions.attach(restore, 0, 2, 1, 1)
        status = Gtk.Label(label='', xalign=0)
        status.set_ellipsize(Pango.EllipsizeMode.END)
        status.set_max_width_chars(28)
        status.connect('notify::label', lambda w, *_: w.set_tooltip_text(w.get_text()))
        grid.attach(status, 0, 3, 1, 1)

        def apply_corrections(path, values, cancelled, bw=False):
            if not bw and all(abs(values[k]-default) < .00001 for k, default in {'brightness':0,'contrast':0,'gamma':1,'shadow':0,'highlight':100}.items()):
                return
            # scanimage emits binary P5/P6 PNM at 8 bits per channel.
            with open(path, 'rb') as src:
                def token():
                    result = bytearray()
                    while True:
                        ch = src.read(1)
                        if not ch: raise ValueError(_('Unvollständiger PNM-Kopf.'))
                        if ch == b'#': src.readline(); continue
                        if not ch.isspace(): result.extend(ch); break
                    while True:
                        ch = src.read(1)
                        if not ch or ch.isspace(): break
                        result.extend(ch)
                    return bytes(result)
                magic, width, height, maximum = [token() for _ in range(4)]
                if magic not in (b'P5', b'P6') or maximum != b'255':
                    raise ValueError(_('Bildkorrektur benötigt ein 8-Bit-PNM-Bild.'))
                offset = src.tell()
            lut = make_lut(values, bw)
            with open(path, 'r+b') as out:
                out.seek(offset)
                remaining = int(width)*int(height)*(3 if magic == b'P6' else 1)
                while remaining and not cancelled.is_set():
                    data = out.read(min(1048576, remaining))
                    if not data: raise ValueError(_('Unvollständige Scandatei.'))
                    out.seek(-len(data), 1)
                    out.write(data.translate(lut))
                    remaining -= len(data)

        def make_lut(values, bw=False):
            lo, hi = values['shadow']/100, values['highlight']/100
            def transform(i):
                x = max(0., min(1., (i/255-lo)/(hi-lo)))
                x = (x-.5) * (2**(values['contrast']/100*2)) + .5 + values['brightness']/100
                x = max(0., min(1., x)) ** (1/values['gamma'])
                return (255 if round(x*255) >= values['threshold'] else 0) if bw else round(x*255)
            return bytes(transform(i) for i in range(256))

        selection = [0., 0., 1., 1.]
        def valid_frame(value):
            if isinstance(value, (list, tuple)) and len(value) == 4 and all(type(v) in (int,float) and 0 <= v <= 1 and math.isfinite(v) for v in value):
                a,b,c,d = value
                if (c-a)*bed[0] >= 1.999 and (d-b)*bed[1] >= 1.999:
                    return list(value)
            return [0.,0.,1.,1.]
        def store_frame(*unused):
            if save_settings(None, {'saved_frame': selection[:]}):
                status.set_text(_('Auswahlrahmen gespeichert.'))
        def load_frame(*unused):
            value = profile().get('saved_frame', profile().get('last_frame'))
            if value is None:
                status.set_text(_('Noch kein Auswahlrahmen gespeichert.'))
                return
            selection[:] = valid_frame(value)
            preview.queue_draw()
            status.set_text(_('Auswahlrahmen geladen.'))
        def reset_frame(*unused):
            selection[:] = [0.,0.,1.,1.]
            preview.queue_draw()
        frame_buttons = [settings_button(_('Speichern'), store_frame, 4),
                         settings_button(_('Laden'), load_frame, 5),
                         settings_button(_('Zurücksetzen'), reset_frame, 6)]
        actions.attach(section_line(), 0, 7, 1, 1)
        settings_button(_('Hilfe und Bedienung'), show_help, 8)
        support_button = settings_button('Support the Forge', open_support, 9)
        support_button.set_tooltip_text(_('RÚNASMID freiwillig unterstützen – öffnet Ko-fi im Browser.'))
        actions.insert_row(4)
        actions.attach(Gtk.Label(label=_('Auswahl'), xalign=0), 0, 4, 1, 1)
        actions.insert_row(8)
        actions.insert_row(9)
        auto_button = Gtk.Button(label=_('Automatisch auswählen'))
        auto_button.set_sensitive(False)
        actions.attach(auto_button, 0, 8, 1, 1)
        auto_check = Gtk.CheckButton()
        auto_label = Gtk.Label(label=_('Nach jedem Vorschau-Scan automatisch auswählen'), xalign=0)
        auto_label.set_line_wrap(True)
        auto_label.set_max_width_chars(25)
        auto_check.add(auto_label)
        auto_check.set_active(saved.get('auto_content') is True)
        auto_check.connect('toggled', lambda w: save_settings(None, {'auto_content': w.get_active()}))
        actions.attach(auto_check, 0, 9, 1, 1)
        picture = [None]
        raw_picture = [None]
        def auto_select(*unused):
            raw = raw_picture[0]
            if raw is None: return
            frame = detect_content(raw.get_pixels(), raw.get_width(), raw.get_height(), raw.get_rowstride(), raw.get_n_channels(), bed)
            if frame is None:
                reset_frame()
                status.set_text(_('Kein Inhalt erkannt. Gesamte Scanfläche ausgewählt.'))
                return
            selection[:] = valid_frame(frame)
            preview.queue_draw()
            status.set_text(_('Inhalt automatisch ausgewählt.'))
        auto_button.connect('clicked', auto_select)
        pending = [0]
        def refresh_preview():
            pending[0] = 0
            raw = raw_picture[0]
            if raw is not None:
                lut = make_lut(corrections(), mode.get_active_id() == 'BW')
                data = raw.get_pixels().translate(lut)
                picture[0] = GdkPixbuf.Pixbuf.new_from_bytes(
                    GLib.Bytes.new(data), GdkPixbuf.Colorspace.RGB, False, 8,
                    raw.get_width(), raw.get_height(), raw.get_rowstride())
                preview.queue_draw()
            return False
        def changed(scale, key):
            shadow = controls['shadow'][0]
            highlight = controls['highlight'][0]
            if shadow.get_value() >= highlight.get_value():
                if key == 'shadow':
                    highlight.set_value(shadow.get_value()+1)
                else:
                    shadow.set_value(highlight.get_value()-1)
            if pending[0]: GLib.source_remove(pending[0])
            pending[0] = GLib.timeout_add(60, refresh_preview)
        for key, (scale, default) in controls.items():
            scale.connect('value-changed', changed, key)
        mode.connect('changed', lambda *args: reset())
        drag = [None]
        hover = [None]
        hover_kind = [None]
        def bounds():
            w, h = preview.get_allocated_width(), preview.get_allocated_height()
            ratio = bed[0] / bed[1]
            pw = min(w, h * ratio)
            ph = pw / ratio
            return 0, 0, pw, ph
        def point(event):
            x,y,w,h = bounds()
            return max(0.,min(1.,(event.x-x)/w)), max(0.,min(1.,(event.y-y)/h))
        def draw(widget, cr):
            x,y,w,h = bounds()
            cr.set_source_rgb(.9,.9,.9); cr.rectangle(x,y,w,h); cr.fill()
            if picture[0] is not None:
                pix = picture[0].scale_simple(max(1,int(w)),max(1,int(h)),GdkPixbuf.InterpType.NEAREST if mode.get_active_id() == 'BW' else GdkPixbuf.InterpType.BILINEAR)
                Gdk.cairo_set_source_pixbuf(cr,pix,x,y); cr.paint()
                a,b,c,d = selection
                cr.set_source_rgba(0,0,0,.4)
                for rect in [(x,y,w,b*h),(x,y+d*h,w,(1-d)*h),(x,y+b*h,a*w,(d-b)*h),(x+c*w,y+b*h,(1-c)*w,(d-b)*h)]:
                    cr.rectangle(*rect)
                cr.fill()
                cr.set_source_rgb(.15,.55,1); cr.set_line_width(2)
                cr.rectangle(x+a*w,y+b*h,(c-a)*w,(d-b)*h); cr.stroke()
                for hx,hy in [(a,b),(c,b),(a,d),(c,d),((a+c)/2,b),((a+c)/2,d),(a,(b+d)/2),(c,(b+d)/2)]:
                    cr.set_source_rgb(1,1,1); cr.rectangle(x+hx*w-3,y+hy*h-3,6,6); cr.fill_preserve()
                    cr.set_source_rgb(.15,.55,1); cr.set_line_width(1); cr.stroke()
                if hover[0] is not None and drag[0] is None:
                    kind, rect = active_zone(*hover[0], fixed=hover_kind[0])
                    if rect is not None and kind != 'move':
                        cr.set_source_rgba(1,.75,.1,.20); cr.rectangle(*rect); cr.fill_preserve()
                        cr.set_source_rgb(1,.75,.1); cr.set_line_width(1.5); cr.stroke()
            return False
        def active_zone(ex, ey, fixed=None):
            x,y,w,h = bounds()
            a,b,c,d = selection
            l,t,r,bot = x+a*w,y+b*h,x+c*w,y+d*h
            if fixed is None and not (l <= ex <= r and t <= ey <= bot):
                return 'new', None
            zx,zy = min(32.,(r-l)/3),min(32.,(bot-t)/3)
            hx = 'w' if ex < l+zx else 'e' if ex > r-zx else ''
            hy = 'n' if ey < t+zy else 's' if ey > bot-zy else ''
            if fixed is not None:
                if fixed == 'new': return 'new', None
                hx = 'w' if 'w' in fixed and fixed != 'move' else 'e' if fixed != 'move' and 'e' in fixed else ''
                hy = 'n' if 'n' in fixed else 's' if 's' in fixed else ''
            xx,ww = (l,zx) if hx=='w' else (r-zx,zx) if hx=='e' else (l+zx,r-l-2*zx)
            yy,hh = (t,zy) if hy=='n' else (bot-zy,zy) if hy=='s' else (t+zy,bot-t-2*zy)
            return hy+hx or 'move', (xx,yy,ww,hh)
        def hit(event):
            return active_zone(event.x,event.y)[0]
        def update_hover(widget,event):
            if picture[0] is None or not is_flatbed(source.get_active_id()):
                return False
            hover[0] = (event.x,event.y)
            kind = hit(event)
            hover_kind[0] = kind
            cursor(kind)
            if not preview.has_focus():
                preview.grab_focus()
            preview.queue_draw()
            return False
        def leave_hover(widget,event):
            hover[0] = None
            hover_kind[0] = None
            preview.queue_draw()
            return False
        def cursor(kind):
            names = {'new':'crosshair','move':'move','n':'n-resize','s':'s-resize',
                     'w':'w-resize','e':'e-resize','nw':'nw-resize','ne':'ne-resize',
                     'sw':'sw-resize','se':'se-resize'}
            window = preview.get_window()
            if window is not None:
                window.set_cursor(Gdk.Cursor.new_from_name(window.get_display(),names[kind]))
        def shifted(rect,dx,dy):
            a,b,c,d = rect
            dx = max(-a,min(1-c,dx)); dy = max(-b,min(1-d,dy))
            return [a+dx,b+dy,c+dx,d+dy]
        def press(widget,event):
            if event.button != 1 or picture[0] is None or not is_flatbed(source.get_active_id()):
                return False
            preview.grab_focus()
            kind = hit(event)
            # Ctrl+drag also permits a new selection inside the existing one.
            if event.state & Gdk.ModifierType.CONTROL_MASK:
                kind = 'new'
            elif kind == 'new':
                return True  # Protect the existing selection from accidental clicks.
            drag[0] = (kind,point(event),selection[:])
            cursor(kind)
            return True
        def motion(widget,event):
            if picture[0] is None:
                return False
            if drag[0] is None:
                update_hover(widget,event); return True
            kind,(px,py),old = drag[0]
            qx,qy = point(event)
            dx,dy = qx-px,qy-py
            a,b,c,d = old
            mx,my = 2/bed[0],2/bed[1]
            if kind == 'new':
                selection[:] = [min(px,qx),min(py,qy),max(px,qx),max(py,qy)]
            elif kind == 'move':
                selection[:] = shifted(old,dx,dy)
            else:
                if 'w' in kind: a = max(0,min(c-mx,a+dx))
                if 'e' in kind: c = min(1,max(a+mx,c+dx))
                if 'n' in kind: b = max(0,min(d-my,b+dy))
                if 's' in kind: d = min(1,max(b+my,d+dy))
                selection[:] = [a,b,c,d]
            preview.queue_draw()
            return True
        def release(widget,event):
            if event.button != 1 or drag[0] is None:
                return False
            old = drag[0][2]
            motion(widget,event); drag[0] = None
            if (selection[2]-selection[0])*bed[0] < 1.999 or (selection[3]-selection[1])*bed[1] < 1.999:
                selection[:] = old
            update_hover(widget,event); preview.queue_draw()
            return True
        def keypress(widget,event):
            if picture[0] is None or drag[0] is not None:
                return False
            directions = {Gdk.KEY_Left:(-1,0),Gdk.KEY_Right:(1,0),Gdk.KEY_Up:(0,-1),Gdk.KEY_Down:(0,1)}
            if event.keyval not in directions:
                return False
            dx,dy = directions[event.keyval]
            if not is_flatbed(source.get_active_id()):
                return False
            kind = hover_kind[0]
            if kind is None or kind == 'new':
                kind = 'move'
            try:
                resolution = float(dpi.get_active_id())
                if resolution <= 0: return False
            except (TypeError, ValueError):
                return False
            step = 25.4 / resolution * (10 if event.state & Gdk.ModifierType.SHIFT_MASK else 1)
            dx,dy = dx*step/bed[0],dy*step/bed[1]
            if kind == 'move':
                selection[:] = shifted(selection,dx,dy)
            else:
                a,b,c,d = selection
                mx,my = 2/bed[0],2/bed[1]
                if 'w' in kind: a = max(0,min(c-mx,a+dx))
                if 'e' in kind: c = min(1,max(a+mx,c+dx))
                if 'n' in kind: b = max(0,min(d-my,b+dy))
                if 's' in kind: d = min(1,max(b+my,d+dy))
                selection[:] = [a,b,c,d]
            preview.queue_draw()
            return True
        preview.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.KEY_PRESS_MASK | Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        preview.connect('draw',draw); preview.connect('button-press-event',press)
        preview.connect('motion-notify-event',motion); preview.connect('button-release-event',release)
        preview.connect('enter-notify-event',update_hover)
        preview.connect('leave-notify-event',leave_hover)
        preview.connect('key-press-event',keypress)
        def is_flatbed(value):
            return value == 'Flatbed' or value == '__default__'
        ready = [False]
        def reset(*unused):
            update_papers()
            paper.set_sensitive(ready[0] and not is_flatbed(source.get_active_id()))
            for button in frame_buttons:
                button.set_sensitive(ready[0] and is_flatbed(source.get_active_id()))
            hover[0] = None; hover_kind[0] = None
            picture[0] = None; raw_picture[0] = None; preview.queue_draw()
            auto_button.set_sensitive(False)
            auto_check.set_sensitive(ready[0] and is_flatbed(source.get_active_id()))
            response_sensitive(101,ready[0] and is_flatbed(source.get_active_id()))
        source.connect('changed',reset)
        load_settings(saved.get('last', saved.get('default')))
        reset()
        selection[:] = valid_frame(saved.get('last_frame', saved.get('saved_frame')))
        def show_error(message, detail=None):
            dialog.present()
            error = Gtk.MessageDialog(transient_for=dialog, modal=True, message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.OK, text=message)
            try:
                loader = GdkPixbuf.PixbufLoader.new_with_type('svg')
                loader.set_size(38, 38)
                loader.write(b'<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48" viewBox="0 0 48 48"><path d="M20.5 5.5 Q24 0 27.5 5.5 L45 37 Q48 43 41 43 H7 Q0 43 3 37 Z" fill="#e53949"/><path d="M24 15 V28" stroke="white" stroke-width="4.5" stroke-linecap="round"/><circle cx="24" cy="35" r="2.5" fill="white"/></svg>')
                loader.close()
                image = Gtk.Image.new_from_pixbuf(loader.get_pixbuf())
                image.show()
                error.set_image(image)
            except GLib.Error:
                pass  # Keep the standard GTK error icon as fallback.
            if detail is not None: error.format_secondary_text(detail)
            error.set_keep_above(False)
            try: error.run()
            finally: error.destroy()
        def acquire(path, args, frame, adjustments, importer=None):
            cancelled = threading.Event()
            cancelled_process = [False]
            state = {'phase': _('Scanner wird gesucht …'), 'progress': None}
            batch = frame is None and not is_flatbed(args[2])
            batch_dir = Path(path).parent / 'batch'
            if batch:
                batch_dir.mkdir(exist_ok=True)
                for old in batch_dir.glob('Seite-*.pnm'): old.unlink()
            def run_process(command, output, timeout, progress=False, batch_mode=False):
                # A regular temporary file avoids stderr pipe deadlocks.
                with tempfile.TemporaryFile() as errors:
                    with subprocess.Popen(command, stdout=output, stderr=errors, env=env) as proc:
                        start = time.monotonic()
                        offset = 0
                        tracker = ScanProgress(batch_mode)
                        while True:
                            if cancelled.is_set() or time.monotonic()-start > timeout:
                                proc.terminate()
                                try:
                                    proc.wait(timeout=3)
                                except subprocess.TimeoutExpired:
                                    proc.kill()
                                    proc.wait()
                                if cancelled.is_set():
                                    cancelled_process[0] = True
                                    return False
                                raise RuntimeError(_('Zeitlimit beim Scannerzugriff überschritten.'))
                            if progress:
                                chunk = os.pread(errors.fileno(), 65536, offset)
                                offset += len(chunk)
                                if chunk:
                                    if batch_mode: start = time.monotonic()
                                    tracker.feed(chunk)
                                state.update(phase=tracker.phase, progress=tracker.progress)
                            if proc.poll() is not None:
                                break
                            cancelled.wait(0.1)
                        if progress:
                            tracker.feed(os.pread(errors.fileno(), 65536, offset), final=True)
                            state.update(phase=tracker.phase, progress=None)
                        if proc.returncode:
                            errors.seek(0)
                            raise RuntimeError(errors.read().decode(errors='replace'))
                        return True
            env = os.environ.copy()
            for key in ('LD_LIBRARY_PATH', 'LD_PRELOAD', 'SANE_CONFIG_DIR', 'SANE_DLL_PATH'):
                env.pop(key, None)
            env['LC_ALL'] = 'C'
            selected_device = device_box.get_active_id()
            selected_paper = paper.get_active_id()
            selected_custom = tuple(custom_paper)
            selected_calibration = calibration(selected_device)
            def scan_worker():
                device = selected_device
                if not device: raise RuntimeError(_('Bitte Scanner auswählen.'))
                if cancelled.is_set(): return
                def scan_device(device):
                    state['phase'] = _('Dokument wird eingelesen …')
                    state['progress'] = None
                    base = [scanimage_path(),'-d',device,'--format=pnm']
                    if args[2]!='__default__': base += ['--source',args[2]]
                    base += ['--mode',('Gray' if args[1]=='BW' else args[1]),'--resolution',dpi_argument(float(args[0]))]
                    if device == 'test:0': base += ['--test-picture','Grid']
                    scan_geometry = []
                    plan = None
                    software_frame = None
                    if frame is not None or not is_flatbed(args[2]):
                        with tempfile.TemporaryFile() as listing:
                            if not run_process(base+['--all-options'], listing, 30): return False
                            listing.seek(0)
                            opts = options(listing.read().decode(errors='replace'))
                        if frame is None:
                            try:
                                g = paper_geometry(opts, selected_paper, selected_custom)
                            except (ValueError, KeyError) as exc:
                                detail = str(exc) if isinstance(exc, ValueError) else _('Scanner meldet keine nutzbare Papiergeometrie.')
                                raise PaperGeometryError(detail) from exc
                        else:
                            g = core_geometry(opts, frame, selected_calibration)
                        if frame is not None and software_crop_required(device, args[2]):
                            # Map the calibrated rectangle onto the actual full raster.
                            software_frame = (g['-l']/opts['-x']['maximum'], g['-t']/opts['-y']['maximum'], g['-x']/opts['-x']['maximum'], g['-y']/opts['-y']['maximum'])
                            g = core_geometry(opts, (0.,0.,1.,1.), {'x':0.,'y':0.})
                        elif frame is not None:
                            g, plan = edge_plan(g, opts, float(args[0]), device, args[2])
                        for k,v in g.items(): scan_geometry += [k, str(v)]
                    if batch:
                        return run_process(base+['-p']+scan_geometry+['--batch='+str(batch_dir/'Seite-%06d.pnm'),'--batch-start=1'], subprocess.DEVNULL, 240, True, True)
                    with open(path, 'wb') as output:
                        success = run_process(base+['-p']+scan_geometry, output, 240, True)
                    if success and not cancelled.is_set():
                        crop_right(path, plan, cancelled)
                        if software_frame is not None:
                            crop_frame(path, software_frame, cancelled)
                    return success
                try:
                    success = scan_device(device)
                except RuntimeError as exc:
                    if cancelled.is_set() or (batch and any(batch_dir.glob('Seite-*.pnm'))) or 'open of device' not in str(exc) or 'failed:' not in str(exc): raise
                    state['phase'] = _('Scannerverbindung wird erneuert …')
                    with tempfile.TemporaryFile() as listing:
                        if not run_process([scanimage_path(),'-f','%d%n'], listing, 30): return
                        listing.seek(0)
                        if device not in listing.read().decode(errors='replace').splitlines(): raise RuntimeError(_('Scanner nicht mehr gefunden.')) from exc
                    success = scan_device(device)
                if success and not cancelled.is_set():
                    state.update(phase=_('Bildkorrekturen werden angewendet …'), progress=None)
                    paths = sorted(batch_dir.glob('Seite-*.pnm')) if batch else [Path(path)]
                    if not paths: raise RuntimeError(_('Keine Seiten eingelesen. Bitte Papier einlegen.'))
                    for i, page in enumerate(paths, 1):
                        if cancelled.is_set(): return
                        state.update(phase=_('Bildkorrekturen: Seite {page} von {total} …').format(page=i, total=len(paths)), progress=(i-1)/len(paths))
                        header(page)
                        apply_corrections(page, adjustments, cancelled, args[1] == 'BW')
                    state['paths'] = paths
                    state['device'] = device
            wait = Gtk.Dialog(title=_('Scannen – Bitte warten'))
            wait.set_transient_for(dialog)
            wait.set_modal(True)
            wait.set_destroy_with_parent(False)
            wait.set_keep_above(False)
            wait.set_default_size(380, 120)
            button = wait.add_button(_('Abbrechen'), Gtk.ResponseType.CANCEL)
            area = wait.get_content_area()
            area.set_border_width(18)
            area.set_spacing(12)
            label = Gtk.Label(label=state['phase'])
            area.add(label)
            bar = Gtk.ProgressBar(show_text=True)
            bar.set_text(_('Bitte warten …'))
            area.add(bar)
            def cancel(*unused):
                if state.get('import_started'): return True
                cancelled.set()
                button.set_sensitive(False)
                label.set_text(_('Scan wird abgebrochen …'))
                return True
            wait.connect('response', cancel)
            wait.connect('delete-event', cancel)
            wait.show_all()
            wait.present()
            loop = GLib.MainLoop()
            with ThreadPoolExecutor(max_workers=1) as executor:
                def worker_with_release():
                    try: scan_worker()
                    finally:
                        if cancelled_process[0]: time.sleep(2)
                future = executor.submit(worker_with_release)
                finished_at = [None]
                import_steps = [None]
                import_error = [None]
                def poll():
                    if future.done():
                        if cancelled.is_set() or future.exception() is not None or not state.get('paths'):
                            loop.quit()
                            return False
                        if importer is not None and finished_at[0] is None:
                            if import_steps[0] is None:
                                state['import_started'] = True
                                button.set_sensitive(False)
                                label.set_text(_('Scan wird in GIMP geöffnet …'))
                                bar.pulse()
                                import_steps[0] = iter(importer(state['paths']))
                                return True
                            try:
                                next(import_steps[0])
                                bar.pulse()
                                return True
                            except StopIteration:
                                pass
                            except Exception as exc:
                                import_error[0] = exc
                                loop.quit()
                                return False
                        if finished_at[0] is None:
                            finished_at[0] = time.monotonic()
                            label.set_text(_('Fertig'))
                            bar.set_fraction(1.0)
                            bar.set_text(_('Fertig'))
                            button.set_sensitive(False)
                        if time.monotonic() - finished_at[0] >= 0.8:
                            loop.quit()
                            return False
                        return True
                    if not cancelled.is_set():
                        label.set_text(state['phase'])
                    bar.set_text(_('Abbruch …') if cancelled.is_set() else _('Bitte warten …'))
                    bar.pulse()
                    return True
                GLib.timeout_add(100, poll)
                try:
                    loop.run()
                finally:
                    wait.destroy()
                if cancelled.is_set():
                    return False
                future.result()
                if import_error[0] is not None: raise import_error[0]
            if state.get('device') and state['device'] != saved.get('scanner_device'):
                save_settings(None, {'scanner_device': state['device']})
            return state.get('paths', False)
        def factory_calibration(device):
            if re.fullmatch(r'airscan:e\d+:Brother MFC-L3710CW series',device or '',re.I): return {'x':1.6,'y':3.0}
            return {'x':0.,'y':0.}
        def valid_calibration(data, defaults):
            result = defaults.copy()
            if isinstance(data, dict):
                for axis in ('x', 'y'):
                    value = data.get(axis)
                    if type(value) in (int, float) and -20 <= value <= 20 and math.isfinite(value):
                        result[axis] = float(value)
            return result
        def default_calibration(device):
            factory_values = factory_calibration(device)
            return valid_calibration(profiles.get(device, {}).get('calibration_default'), factory_values)
        def calibration(device):
            return valid_calibration(profiles.get(device, {}).get('calibration'), default_calibration(device))
        def edit_calibration(*unused):
            device = active_profile[0]
            if busy[0] or not device or device != device_box.get_active_id(): return
            window = Gtk.Dialog(title=_('Scanner kalibrieren'), transient_for=dialog, modal=True)
            window.set_keep_above(False)
            window.add_button(_('Zurücksetzen'), 102)
            window.add_button(_('Abbrechen'), Gtk.ResponseType.CANCEL)
            window.add_button(_('Speichern'), Gtk.ResponseType.OK)
            panel = Gtk.Grid(column_spacing=12, row_spacing=12, margin=18)
            window.get_content_area().pack_start(panel, True, True, 0)
            panel.attach(Gtk.Label(label=device, xalign=0), 0, 0, 2, 1)
            values = calibration(device)
            spins = {}
            for row, axis, label in ((1,'x',_('Horizontal (X) in mm')),(2,'y',_('Vertikal (Y) in mm'))):
                spin = Gtk.SpinButton.new_with_range(-20,20,.1)
                spin.set_digits(2)
                spin.set_value(values[axis])
                panel.attach(Gtk.Label(label=label,xalign=0),0,row,1,1)
                panel.attach(spin,1,row,1,1)
                spins[axis] = spin
            save_default = Gtk.CheckButton(label=_('Als gerätespezifische Standardwerte speichern'))
            save_default.set_active(False)
            panel.attach(save_default,0,3,2,1)
            note = Gtk.Label(label=_('Positive Werte: rechts / unten.\nZurücksetzen lädt die gespeicherten Standardwerte dieses Scanners.\nOhne eigene Standardwerte gelten die Programmvorgaben.'),xalign=0)
            note.set_line_wrap(True)
            panel.attach(note,0,4,2,1)
            window.show_all()
            try:
                while True:
                    response = window.run()
                    if response == 102:
                        for axis,value in default_calibration(device).items(): spins[axis].set_value(value)
                        continue
                    if response == Gtk.ResponseType.OK:
                        for spin in spins.values(): spin.update()
                        device_profile = profile()
                        previous = {key: device_profile[key] for key in ('calibration', 'calibration_default') if key in device_profile}
                        new_values = {axis:spin.get_value() for axis,spin in spins.items()}
                        device_profile['calibration'] = new_values
                        if save_default.get_active():
                            device_profile['calibration_default'] = new_values.copy()
                        if not save_settings(None):
                            for key in ('calibration', 'calibration_default'):
                                if key in previous: device_profile[key] = previous[key]
                                else: device_profile.pop(key, None)
                            continue
                        status.set_text(_('Geräte-Standardwerte gespeichert.') if save_default.get_active() else _('Scannerkalibrierung gespeichert.'))
                    break
            finally: window.destroy()
        calibrate_button.connect('clicked', edit_calibration)
        def query(*args):
            env=os.environ.copy()
            for k in ('LD_LIBRARY_PATH','LD_PRELOAD','SANE_CONFIG_DIR','SANE_DLL_PATH'): env.pop(k,None)
            env['LC_ALL']='C'
            result=subprocess.run([scanimage_path(),*args],capture_output=True,text=True,env=env,timeout=30,check=True)
            return result.stdout
        def fill(widget, values, preferred):
            widget.remove_all()
            for value,label in values: widget.append(value,label)
            if not widget.set_active_id(preferred): widget.set_active(0)
        busy = [False]
        alive = [True]
        cache = saved.get("scanner_parameters", {})
        if not isinstance(cache, dict): cache = {}
        def set_busy(value):
            busy[0] = value
            ready[0] = False
            for scale, _default in controls.values(): scale.set_sensitive(False)
            restore.set_sensitive(False)
            for widget in [actions.get_child_at(0,0), actions.get_child_at(0,1), *frame_buttons, auto_button, auto_check]:
                widget.set_sensitive(False)
            preview.set_sensitive(False)
            calibrate_button.set_sensitive(False)
            if value: spinner.start()
            else: spinner.stop()
            for widget in (device_box, refresh_devices, brand):
                widget.set_sensitive(not value)
            for widget in (dpi, mode, source, paper): widget.set_sensitive(False)
            response_sensitive(Gtk.ResponseType.OK,False)
            response_sensitive(101,False)
        def background(work, done):
            set_busy(True)
            def worker():
                try: result, error = work(), None
                except Exception as exc: result, error = None, str(exc)
                def finish():
                    if alive[0]:
                        set_busy(False)
                        done(result,error)
                    return False
                GLib.idle_add(finish)
            threading.Thread(target=worker,daemon=True).start()
        source_limits_cache = {}
        def configure(*unused):
            device=device_box.get_active_id()
            if not device or device in ('__searching__', '__unavailable__') or busy[0]: return
            remember_profile()
            active_profile[0] = None
            status.set_text(_('Scanneroptionen werden gelesen …'))
            def work():
                from runasmid_core import device_parameters
                if device not in cache:
                    cache[device]=device_parameters(options(query('-d',device,'--all-options')))
                if device not in source_limits_cache:
                    limits = {}
                    for src in cache[device][2]:
                        if is_flatbed(src): continue
                        try:
                            opts = options(query('-d',device,'--source',src,'--all-options'))
                            dims = tuple(opts[k]['maximum'] for k in ('-x','-y'))
                            if all(math.isfinite(v) and v>0 for v in dims): limits[src] = dims
                        except (OSError, ValueError, KeyError, subprocess.SubprocessError): pass
                    source_limits_cache[device] = limits
                return cache[device], source_limits_cache[device]
            def done(result,error):
                if error:
                    reset(); response_sensitive(101,False)
                    print('RÚNASMID scanner configuration:', error, file=sys.stderr)
                    status.set_text(_('Scanner ist noch beschäftigt.') if busy_error(error) else _('Scanner nicht erreichbar.')); return
                result, limits = result
                paper_limits.clear(); paper_limits.update(limits)
                resolutions,modes,sources,dimensions=result
                bed[:]=dimensions
                right.queue_resize()
                active_profile[0] = device
                if device not in profiles:
                    profiles[device] = ({k:saved[k] for k in ('last','default','last_frame','saved_frame') if k in saved} if device == saved.get('scanner_device') else {})
                old = profile().get('last', profile().get('default', factory))
                fill(dpi,[(v,v+' dpi') for v in resolutions],old.get('dpi'))
                fill(mode,[(v,{'Color':_('Farbe'),'Gray':_('Graustufen'),'BW':_('Schwarzweiß')}.get(v,v)) for v in modes],old.get('mode'))
                fill(source,[(v,{'Flatbed':_('Flachbett'),'ADF':_('Dokumenteneinzug'),'Automatic Document Feeder':_('Dokumenteneinzug'),'__default__':_('Standard')}.get(v,v)) for v in sources],old.get('source'))
                load_settings(old)
                selection[:] = valid_frame(profile().get('last_frame', profile().get('saved_frame')))
                ready[0] = True
                for widget in (dpi, mode, source, preview, restore): widget.set_sensitive(True)
                for scale, _default in controls.values(): scale.set_sensitive(True)
                for row in (0,1): actions.get_child_at(0,row).set_sensitive(True)
                update_threshold()
                reset()
                response_sensitive(Gtk.ResponseType.OK,True)
                calibrate_button.set_sensitive(True)
                save_settings(None, {'scanner_device': device, 'scanner_parameters': cache})
                status.set_text(_('Scanner bereit.'))
            background(work,done)
        def search_devices(*unused):
            if busy[0]: return False
            preferred=device_box.get_active_id() or saved.get('scanner_device')
            if preferred in ('__searching__', '__unavailable__'): preferred=saved.get('scanner_device')
            remember_profile()
            active_profile[0] = None
            previous = [(row[1], row[0]) for row in device_box.get_model() if row[1] not in ('__searching__', '__unavailable__')]
            previous = [(v,l) for v,l in previous if v in visible_devices([v], DEVELOPER_MODE)]
            device_box.handler_block(device_handler)
            try:
                device_box.remove_all()
                device_box.append('__searching__', _('Scanner werden gesucht …'))
                device_box.set_active(0)
            finally: device_box.handler_unblock(device_handler)
            status.set_text(_('Scanner werden gesucht …'))
            def work():
                ids = visible_devices(query('-f','%d%n').splitlines(), DEVELOPER_MODE)
                return [(v, scanner_label_text(v)) for v in ids if v]
            def done(rows,error):
                if error:
                    device_box.handler_block(device_handler)
                    try:
                        device_box.remove_all()
                        for value, label in previous: device_box.append(value, label)
                        if previous:
                            if not device_box.set_active_id(preferred): device_box.set_active(0)
                        else:
                            device_box.append('__unavailable__', _('Scannersuche fehlgeschlagen'))
                            device_box.set_active(0)
                    finally: device_box.handler_unblock(device_handler)
                    print('RÚNASMID scanner discovery:', error, file=sys.stderr)
                    status.set_text(_('Scannersuche fehlgeschlagen.'))
                    if previous: configure()
                    else: reset()
                    return
                cache.clear(); source_limits_cache.clear()
                if not rows:
                    device_box.handler_block(device_handler)
                    try: fill(device_box, [('__unavailable__', _('Kein Scanner gefunden'))], None)
                    finally: device_box.handler_unblock(device_handler)
                    reset()
                    status.set_text(_('Kein Scanner gefunden.'))
                    save_settings(None, {'scanner_list': [], 'scanner_parameters': cache})
                    return
                device_box.handler_block(device_handler)
                try: fill(device_box,rows,preferred)
                finally: device_box.handler_unblock(device_handler)
                save_settings(None, {'scanner_list': rows, 'scanner_parameters': cache})
                if preferred and not preferred.startswith("test:") and preferred not in dict(rows):
                    device_box.set_active(-1)
                    reset()
                    status.set_text(_('Bitte Scanner auswählen.'))
                else: configure()
            background(work,done)
            return False
        device_handler=device_box.connect('changed',configure)
        refresh_devices.connect('clicked',search_devices)
        def startup():
            rows = [(v,l) for v,l in restore_scanners(saved) if not v.startswith("test:") or DEVELOPER_MODE]
            if not rows: return search_devices()
            device_box.handler_block(device_handler)
            try: fill(device_box, rows, saved.get('scanner_device'))
            finally: device_box.handler_unblock(device_handler)
            configure()
            return False
        try:
            with tempfile.TemporaryDirectory(prefix='gimp-scan-') as folder:
                path = os.path.join(folder, 'Scan.pnm')
                css = Gtk.CssProvider()
                css.load_from_data(b'button { min-height: 18px; padding: 2px 6px; } combobox button { min-height: 18px; padding: 2px 4px; } scale { padding: 0 3px; } separator.runasmid-section { background-color: #aaaaaa; min-height: 1px; } button.runasmid-brand:hover, button.runasmid-brand:focus { background-image: none; background-color: rgba(67, 137, 184, 0.16); }')
                def compact(widget):
                    widget.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
                    if isinstance(widget, Gtk.Container):
                        for child in widget.get_children(): compact(child)
                compact(dialog)
                dialog.show_all()
                # Fit the initial window to the monitor and the control panel.
                panel_width = grid.get_preferred_width()[1]
                panel_height = grid.get_preferred_height_for_width(panel_width)[1]
                screen = dialog.get_screen()
                monitor = screen.get_monitor_at_window(dialog.get_window())
                workarea = screen.get_monitor_workarea(monitor)
                max_width = max(1, workarea.width - 32)
                max_height = max(1, workarea.height - 64)
                # Reserve the complete natural width of the control panel.
                panel_scroll.set_min_content_width(panel_width)
                left.set_size_request(max(panel_width, brand.get_preferred_width()[1]), -1)
                fh = footer.get_preferred_height()[1]
                fw = footer.get_preferred_width()[0]
                brand_h = brand.get_preferred_height()[1]
                panel_scroll.set_min_content_height(panel_height)
                ratio = bed[0] / bed[1]
                min_page_w = max(240, fw)
                min_page_h = math.ceil(min_page_w / ratio)
                preview.set_size_request(min_page_w, min_page_h)
                left_min_h = panel_height + brand_h + left.get_spacing()
                right_min_h = min_page_h + fh + 16
                layout.set_size_request(-1, max(left_min_h, right_min_h))
                min_w = dialog.get_preferred_width()[0]
                min_h = dialog.get_preferred_height()[0]
                if min_h > max_height or min_w > max_width:
                    panel_scroll.set_min_content_height(180)
                    layout.set_size_request(-1, -1)
                    min_w = dialog.get_preferred_width()[0]
                    min_h = dialog.get_preferred_height()[0]
                hints = Gdk.Geometry()
                hints.min_width, hints.min_height = min_w, min_h
                dialog.set_geometry_hints(None, hints, Gdk.WindowHints.MIN_SIZE)
                # Size the initial page from the usable height, including the
                # panel minimum. Derive width from that same page height.
                extra_w = max(0, min_w - min_page_w)
                extra_h = max(0, min_h - max(left_min_h, right_min_h))
                target_h = max(min_page_h, left_min_h - fh - 16,
                               int(max_height * .75) - extra_h - fh - 16)
                page_width = min(max(min_page_w, math.ceil(target_h * ratio)),
                                 max(min_page_w, max_width - extra_w))
                page_h = math.ceil(page_width / ratio)
                dialog_width = max(min_w, page_width + extra_w)
                dialog_height = max(min_h, min(max_height, max(left_min_h, page_h + fh + 16) + extra_h))
                dialog.set_default_size(dialog_width, dialog_height)
                dialog.resize(dialog_width, dialog_height)
                dialog.present()
                set_busy(True)
                busy[0] = False
                GLib.idle_add(startup)
                while True:
                    response = dialog.run()
                    args = [dpi.get_active_id(), mode.get_active_id(), source.get_active_id()]
                    if response in (101, Gtk.ResponseType.OK) and (busy[0] or not ready[0]): continue
                    if response in (101, Gtk.ResponseType.OK):
                        try:
                            adjustments = corrections()
                        except ValueError as exc:
                            Gimp.message(str(exc)); continue
                    if response in (101, Gtk.ResponseType.OK):
                        status.set_text(_('Scanner bereit.'))
                    if response == 101:
                        if not is_flatbed(args[2]): continue
                        try:
                            if acquire(path, [min(combo_ids(dpi),key=lambda v:abs(float(v)-100)),('Gray' if args[1] == 'BW' else args[1]),args[2]], (0.,0.,1.,1.), {key: default for key, (scale, default) in controls.items()}):
                                raw_picture[0] = GdkPixbuf.Pixbuf.new_from_file(path)
                                if pending[0]: GLib.source_remove(pending[0])
                                refresh_preview()
                                auto_button.set_sensitive(True)
                                if auto_check.get_active(): auto_select()
                        except Exception as exc:
                            print('RÚNASMID scan error:', repr(exc), file=sys.stderr)
                            kind = scan_error(exc)
                            if kind == 'busy': status.set_text(_('Scanner ist noch beschäftigt.'))
                            elif kind in ('connection', 'timeout'): status.set_text(_('Scanner nicht erreichbar.'))
                            show_error(_('Vorschau fehlgeschlagen'), scan_error_message(exc))
                        dialog.show(); dialog.present(); preview.grab_focus(); continue
                    if response != Gtk.ResponseType.OK:
                        return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, GLib.Error())
                    geometry = None
                    if is_flatbed(args[2]):
                        a,b,c,d = selection
                        geometry = (a,b,c-a,d-b)
                    def import_pages(paths):
                        img = Gimp.file_load(Gimp.RunMode.NONINTERACTIVE, Gio.File.new_for_path(str(paths[0])))
                        if img is None:
                            raise RuntimeError(_('GIMP konnte den Scan nicht öffnen.'))
                        try:
                            if geometry is None:
                                img.get_layers()[0].set_name(_('Seite 01'))
                                yield
                                for i, page in enumerate(paths[1:], 2):
                                    layer = Gimp.file_load_layer(Gimp.RunMode.NONINTERACTIVE, img, Gio.File.new_for_path(str(page)))
                                    if layer is None: raise RuntimeError(_('Seite {page} konnte nicht geöffnet werden.').format(page=i))
                                    layer.set_name(_('Seite {page:02d}').format(page=i))
                                    if not img.insert_layer(layer, None, i-1): raise RuntimeError(_('Seite {page} konnte nicht eingefügt werden.').format(page=i))
                                    yield
                                img.set_selected_layers([img.get_layers()[0]])
                            img.set_resolution(float(args[0]), float(args[0]))
                            Gimp.Display.new(img)
                        except Exception:
                            img.delete()
                            raise
                    try:
                        success = acquire(path,args,geometry,adjustments,import_pages)
                    except Exception as exc:
                        print('RÚNASMID scan error:', repr(exc), file=sys.stderr)
                        kind = scan_error(exc)
                        if kind == 'busy': status.set_text(_('Scanner ist noch beschäftigt.'))
                        elif kind in ('connection', 'timeout'): status.set_text(_('Scanner nicht erreichbar.'))
                        show_error(_('Scan fehlgeschlagen'), scan_error_message(exc))
                        success = False
                    if not success:
                        dialog.show(); dialog.present(); preview.grab_focus()
                        continue
                    save_settings('last', {'last_frame': selection[:]} if is_flatbed(args[2]) else None)
                    break
            return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())
        except Exception as exc:
            print('RÚNASMID unexpected error:', repr(exc), file=sys.stderr)
            Gimp.message(_('Scannen fehlgeschlagen. Technische Details stehen in der Terminalausgabe.'))
            return procedure.new_return_values(Gimp.PDBStatusType.EXECUTION_ERROR, GLib.Error())

        finally:
            alive[0] = False
            remember_profile()
            if active_profile[0]: save_settings(None)
            if pending[0]: GLib.source_remove(pending[0])
            dialog.destroy()
            lock.close()

Gimp.main(Scannen.__gtype__, sys.argv)
