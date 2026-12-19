#!/usr/bin/env python3
# Copyright (C) 2026 Arne Otto
# SPDX-License-Identifier: GPL-3.0-or-later
import argparse, pathlib, io, contextlib, threading
import runasmid_installer_dev51 as core
import live_guard
import subprocess, hashlib, shutil, os, re
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk, GdkPixbuf, GLib, Gdk
P=pathlib.Path
BASE=P(__file__).resolve().parent
parser=argparse.ArgumentParser(description='RÚNASMID Heimdall Installer 2.0')
BUNDLED_ARCHIVE = BASE/'Runasmid-Scan-2.0.zip'
parser.add_argument('archive',type=P,nargs='?',default=BUNDLED_ARCHIVE)
parser.add_argument('--lang',choices=['de','en']); args=parser.parse_args()
if args.lang: core.DE=args.lang=='de'
T=core.tr
EXPECTED = "ab4cb190d7dde6b18b6bf452323c8e3b7a26b7a4eafcf524b0e567bc22efae8f"
def brand_version(path):
    match = re.fullmatch(r'Runasmid-Scan-(\d+(?:\.\d+)*)(?:-dev(\d+(?:\.\d+)*))?\.zip', path.name)
    if not match:
        return 'Version —'
    return 'Version '+match[1]+(' · Dev '+match[2] if match[2] else '')

def package_ok(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() == EXPECTED

def remedy():
    try:
        distro = P('/etc/os-release').read_text().lower()
    except OSError: distro = ''
    if any(x in distro for x in ('ubuntu','debian','zorin','mint')):
        return T('Bitte installieren oder aktualisieren Sie die betreffenden Komponenten über Ihre Paketverwaltung.\n\nBeispiel für Debian- und Ubuntu-basierte Systeme (SANE und GTK/Python):\n\nsudo apt install sane-utils python3-gi gir1.2-gtk-3.0\n\nGIMP 3 und die zugehörigen GI-Bibliotheken müssen aus einer kompatiblen Quelle stammen.', 'Install or update the affected components using your package manager.\n\nExample for Debian and Ubuntu-based systems (SANE and GTK/Python):\n\nsudo apt install sane-utils python3-gi gir1.2-gtk-3.0\n\nGIMP 3 and matching GI libraries must come from a compatible source.')
    return T('Bitte installieren oder aktualisieren Sie die betreffenden Komponenten über Ihre Paketverwaltung.','Install or update the affected components using your distribution package manager.')

def error_text(e):
    v=str(e)
    if isinstance(e, BlockingIOError): return T('Ein anderer Installer hält die Installationssperre. Bitte warten und erneut versuchen.','Another installer holds the lock. Wait and retry.')
    if 'GIMP must be closed' in v: return T('Bitte Bilder speichern und GIMP beenden.','Save your images and close GIMP.')
    if 'Invalid backup' in v: return T('Die Sicherung ist ungültig oder beschädigt. Bitte eine andere Sicherung auswählen.','The backup is invalid or damaged. Select another backup.')
    if 'Package SHA-256' in v: return T('Die Paketprüfsumme stimmt nicht überein. Bitte das Originalpaket erneut beziehen.','Package checksum mismatch. Obtain the original package again.')
    if 'Dependencies missing' in v: return remedy()
    return T('Die Aktion konnte nicht abgeschlossen werden. Details stehen in der Ausgabe.','The action could not be completed. See the output for details.')

def system_check(out):
    error=None
    core.probe(); ok=core.dependencies()
    if not ok:
        names=[line.split(':',2)[1].strip() for line in out.getvalue().splitlines() if line.startswith('FAIL:')]
        names=[T('GIMP-Python-Schnittstelle (GI)','GIMP Python interface (GI)') if name=='Gimp' else name for name in names]
        error=T('Folgende Komponenten fehlen oder sind nicht kompatibel:','The following components are missing or incompatible:')+'\n\n'+'\n'.join('• '+name for name in names)+'\n\n'+remedy()

    return ok,error

class Window(Gtk.Window):
    def __init__(self):
        super().__init__(title='RÚNASMID Scan – Heimdall-Installer 2.0')
        self.root=None; self.target=None; self.busy=False
        self.set_default_size(850,590); self.set_border_width(18)
        self.connect('delete-event',lambda *a:self.busy)
        self.connect('destroy',Gtk.main_quit)
        outer=Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,spacing=22); self.add(outer)
        self.brand=Gtk.Image(); self.brand.set_valign(Gtk.Align.START)
        brand_overlay=Gtk.Overlay(); brand_overlay.set_valign(Gtk.Align.START); brand_overlay.add(self.brand)
        self.brand_label=Gtk.Label(); self.brand_label.set_halign(Gtk.Align.CENTER); self.brand_label.set_valign(Gtk.Align.START); self.brand_label.set_margin_top(295)
        brand_overlay.add_overlay(self.brand_label); brand_overlay.set_overlay_pass_through(self.brand_label,True)
        outer.pack_start(brand_overlay,False,False,0)
        settings=Gtk.Settings.get_default(); settings.connect('notify::gtk-theme-name',self.update_brand); settings.connect('notify::gtk-application-prefer-dark-theme',self.update_brand); self.update_brand()
        right=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=9); outer.pack_start(right,True,True,0)
        frame=Gtk.Frame(); right.pack_start(frame,False,False,0)
        details=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=5); details.set_border_width(12); frame.add(details)
        try:
            self.root=core.detect()
            self.target=self.root/'plug-ins'/core.NAME
        except Exception:
            pass
        for title,value in [(T('Erkannte GIMP-Installation','Detected GIMP installation'),str(self.root) if self.root else T('Nicht erkannt','Not detected')),(T('Installationsziel','Installation destination'),str(self.target) if self.target else '—')]:
            label=Gtk.Label(label=title); label.set_xalign(0); details.pack_start(label,False,False,0)
            info=Gtk.Label(); info.set_markup('<small>'+GLib.markup_escape_text(value)+'</small>'); info.set_line_wrap(True); info.set_selectable(True); info.set_xalign(0); details.pack_start(info,False,False,0)
        self.buttons={}
        for key,de,en in [('install','Installieren','Install'),('update','Aktualisieren','Update'),('uninstall','Deinstallieren','Uninstall'),('restore','Sicherung wiederherstellen','Restore backup'),('check','Systemprüfung','System check'),('recover','Installation reparieren','Repair installation')]:
            b=Gtk.Button(label=T(de,en)); b.connect('clicked',lambda b,k=key:self.action(k)); right.pack_start(b,False,False,0); self.buttons[key]=b
        self.status=Gtk.Label(label=T("Status und Meldungen","Status and messages")); self.status.set_xalign(0); right.pack_start(self.status,False,False,0)
        self.progress=Gtk.ProgressBar(); right.pack_start(self.progress,False,False,0)
        scroll=Gtk.ScrolledWindow(); scroll.set_min_content_height(100); self.log=Gtk.TextView(editable=False,cursor_visible=False,wrap_mode=Gtk.WrapMode.WORD_CHAR); scroll.add(self.log); right.pack_start(scroll,True,True,0)
        footer=Gtk.Box(spacing=8); right.pack_start(footer,False,False,0)
        credits=Gtk.Button(label=T('Danksagungen','Credits')); credits.connect('clicked',self.credits); footer.pack_start(credits,False,False,0)
        quit=Gtk.Button(label=T('Beenden','Exit')); quit.connect('clicked',lambda *a:self.close() if not self.busy else None); footer.pack_end(quit,False,False,0)
        self.deps_ok=None; self.last_status=self.status.get_text(); self.warned_root=None; self.refresh(); GLib.timeout_add(1000,self.watch); GLib.idle_add(self.initial_check)
    def initial_check(self):
        self.action("check"); return False
    def watch(self):
        if not self.busy: self.refresh()
        return True
    def update_brand(self,*a):
        s=Gtk.Settings.get_default(); dark=s.get_property('gtk-application-prefer-dark-theme') or 'dark' in s.get_property('gtk-theme-name').lower()
        self.brand.set_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(BASE/('brand-dark.png' if dark else 'brand-light.png')),300,530,True))
        color='#e5e9ef' if dark else '#172b38'
        self.brand_label.set_markup('<span font_desc="Serif 12" foreground="'+color+'">'+GLib.markup_escape_text(brand_version(BUNDLED_ARCHIVE))+'</span>')
    def refresh(self):
        ready=self.root is not None and self.root.is_dir() and self.root.resolve()==self.root.absolute() and os.geteuid()!=0
        exists=bool(ready and self.target.exists()); backups=bool(ready and core.backup_choices(self.root))
        pending=bool(ready and any(p.exists() or p.is_symlink() for p in (self.root/'runasmid-transaction.json',self.root/'runasmid-pending-old')))
        closed=False
        if ready:
            try: core.ensure_closed(); closed=True
            except Exception: pass
        for k,b in self.buttons.items(): b.set_sensitive(not self.busy and (k=='check' or closed) and (k not in ('install','update') or self.deps_ok is True) and {'install':not exists and not pending,'update':exists and not pending,'uninstall':exists and not pending,'restore':not exists and backups and not pending,'check':True,'recover':pending}[k])
        if not self.busy:
            if pending:
                dark=Gtk.Settings.get_default().get_property('gtk-application-prefer-dark-theme') or 'dark' in Gtk.Settings.get_default().get_property('gtk-theme-name').lower()
                color='#ffc36a' if dark else '#985000'
                warning=T('Unvollständiger Installationsvorgang erkannt','Incomplete installation process detected')
                self.status.set_markup('<span foreground="'+color+'">'+GLib.markup_escape_text(warning)+'</span>')
                if self.warned_root!=self.root:
                    buf=self.log.get_buffer()
                    if buf.get_tag_table().lookup('warning') is None: buf.create_tag('warning',foreground=color)
                    buf.insert_with_tags_by_name(buf.get_start_iter(),warning+'\n'+T('Bitte klicken Sie auf „Installation reparieren“, um einen konsistenten Zustand wiederherzustellen.','Click “Repair installation” to restore a consistent state.')+'\n\n','warning')
                    self.warned_root=self.root
            else:
                self.warned_root=None
                self.status.set_text(self.last_status)
    def pulse(self):
        if not self.busy:return False
        self.progress.pulse(); return True
    def credits(self,*a):
        d=Gtk.Dialog(title=T('Danksagungen','Credits'),transient_for=self,modal=True); d.add_button('OK',Gtk.ResponseType.OK)
        area=d.get_content_area(); area.set_border_width(16); area.set_spacing(12)
        # Foreground of a realized label is reliable even for transparent dialog backgrounds.
        probe=Gtk.Label(label=''); area.pack_start(probe,False,False,0)
        d.show_all()
        fg=probe.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        dark=(0.2126*fg.red+0.7152*fg.green+0.0722*fg.blue)>0.5
        area.remove(probe)
        image=Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(BASE/('credits-dark.svg' if dark else 'credits-light.svg')),220,200,True))
        overlay=Gtk.Overlay(); overlay.add(image)
        version=Gtk.Label(); version.set_halign(Gtk.Align.CENTER); version.set_valign(Gtk.Align.START); version.set_margin_top(155)
        color='#a9c5d5' if dark else '#34596e'
        version.set_markup('<span font_desc="Serif 9" foreground="'+color+'">'+GLib.markup_escape_text(brand_version(BUNDLED_ARCHIVE))+'</span>')
        overlay.add_overlay(version); overlay.set_overlay_pass_through(version,True); area.pack_start(overlay,False,False,0)
        label=Gtk.Label(label='Typography: Norse Bold – © Joël Carrouché\nwww.joelcarrouche.com\n\nGIMP · GTK · SANE · Python\n\n'+T('Danke an die Entwickler dieser Projekte.','Thanks to the developers of these projects.')); label.set_justify(Gtk.Justification.CENTER); area.pack_start(label,False,False,0)
        legal=Gtk.Label(label='© 2026 Arne Otto\nGPL-3.0-or-later\n\n'+T('Entwicklungsunterstützung: ChatGPT (OpenAI)','Development assistance: ChatGPT (OpenAI)')); legal.set_justify(Gtk.Justification.CENTER); area.pack_start(legal,False,False,0)
        d.show_all(); d.run(); d.destroy()
    def action(self,k):
        if self.busy or not self.buttons[k].get_sensitive():return
        backup=None
        if k=='restore':
            d=Gtk.Dialog(title=T('Sicherung auswählen','Select backup'),transient_for=self,modal=True); d.add_button(T('Abbrechen','Cancel'),Gtk.ResponseType.CANCEL); d.add_button('OK',Gtk.ResponseType.OK)
            choices=core.backup_choices(self.root); combo=Gtk.ComboBoxText(); [combo.append_text(p.name) for p in choices]; combo.set_active(len(choices)-1); d.get_content_area().add(combo); d.show_all(); response=d.run(); index=combo.get_active(); d.destroy()
            if response!=Gtk.ResponseType.OK or index<0:return
            backup=choices[index]
        if k!='check':
            d=Gtk.MessageDialog(transient_for=self,modal=True,buttons=Gtk.ButtonsType.YES_NO,text=self.buttons[k].get_label()); d.format_secondary_text(T('Aktion ausführen? GIMP muss geschlossen sein.','Proceed? GIMP must be closed.')+'\n'+str(self.target)); d.set_default_response(Gtk.ResponseType.NO); response=d.run(); d.destroy()
            if response!=Gtk.ResponseType.YES:return
        self.busy=True; self.refresh(); GLib.timeout_add(100,self.pulse); self.status.set_text(T('Bitte warten …','Please wait …'))
        def work():
            out=io.StringIO(); ok=False; error=None
            try:
                with contextlib.redirect_stdout(out):
                    if k=='check':
                        ok,error=system_check(out)
                    else:
                        if k in ('install','update') and not package_ok(args.archive): raise ValueError('Package SHA-256 mismatch')
                        live_guard.execute(self.root,k,args.archive,backup,True)
                    if k!='check':ok=True
            except Exception as e: print(str(e),file=out); error=error_text(e)
            GLib.idle_add(self.done,k,ok,out.getvalue(),error)
        threading.Thread(target=work,daemon=False).start()
    def done(self,k,ok,log,error):
        if k=="check": self.deps_ok=ok
        buf=self.log.get_buffer(); buf.set_text('')
        dark=Gtk.Settings.get_default().get_property('gtk-application-prefer-dark-theme') or 'dark' in Gtk.Settings.get_default().get_property('gtk-theme-name').lower()
        for name,color in [('ok','#70cf91' if dark else '#176b38'),('error','#ff8585' if dark else '#b42332'),('warning','#ffc36a' if dark else '#985000')]:
            tag=buf.get_tag_table().lookup(name)
            if tag is None: buf.create_tag(name,foreground=color)
            else: tag.set_property('foreground',color)
        for line in log.splitlines(True):
            if k=='recover' and ok and line.strip() in ('Transaktion wiederhergestellt.','Transaction recovered.'): line=T('Installation erfolgreich repariert.','Installation repaired successfully.')+'\n'
            tag='ok' if line.startswith('OK:') else 'error' if line.startswith(('FAIL:','ERROR:')) else 'warning' if line.startswith(('WARNUNG:','WARNING:')) else None
            if tag: buf.insert_with_tags_by_name(buf.get_end_iter(),line,tag)
            else: buf.insert(buf.get_end_iter(),line)
        self.last_status=(T('Installation erfolgreich repariert','Installation repaired successfully') if k=='recover' else T('Erfolgreich','Successful')) if ok else T('Fehler – siehe Ausgabe','Failed – see output'); self.status.set_text(self.last_status); self.warned_root=None; self.busy=False; self.progress.set_fraction(0); self.refresh()
        if not ok:
            d=Gtk.MessageDialog(transient_for=self,modal=True,message_type=Gtk.MessageType.ERROR,buttons=Gtk.ButtonsType.OK,text=T('Systemprüfung fehlgeschlagen','System check failed') if k=='check' else T('Aktion fehlgeschlagen','Action failed'))
            icon=Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(BASE/'status-error.svg'),38,38,True)); icon.show(); d.set_image(icon)
            message=error or T('Details stehen in der Ausgabe.','See output for details.')
            command='sudo apt install sane-utils python3-gi gir1.2-gtk-3.0'
            if '\n\n'+command+'\n\n' in message:
                before,after=message.split('\n\n'+command+'\n\n',1)
                d.format_secondary_text(before)
                area=d.get_message_area()
                row=Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,spacing=8)
                entry=Gtk.Entry(); entry.set_text(command); entry.set_editable(False)
                entry.get_style_context().add_class('monospace')
                entry.set_width_chars(32)
                row.pack_start(entry,True,True,0)
                copy=Gtk.Button.new_from_icon_name('edit-copy-symbolic',Gtk.IconSize.BUTTON)
                copy.set_tooltip_text(T('Befehl kopieren','Copy command'))
                copy.get_accessible().set_name(T('Befehl kopieren','Copy command'))
                def copy_command(button):
                    clipboard=Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
                    clipboard.set_text(command,-1); clipboard.store()
                    button.set_image(Gtk.Image.new_from_icon_name('emblem-ok-symbolic',Gtk.IconSize.BUTTON))
                    button.set_tooltip_text(T('Kopiert','Copied'))
                copy.connect('clicked',copy_command)
                row.pack_start(copy,False,False,0); area.pack_start(row,False,False,0)
                label=Gtk.Label(label=after); label.set_line_wrap(True); label.set_xalign(0)
                area.pack_start(label,False,False,0); area.show_all()
            else:
                d.format_secondary_text(message)
            d.run(); d.destroy()
        return False
if __name__=='__main__':
    w=Window(); w.show_all(); Gtk.main()
