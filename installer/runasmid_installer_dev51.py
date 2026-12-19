#!/usr/bin/env python3
# Copyright (C) 2026 Arne Otto
# SPDX-License-Identifier: GPL-3.0-or-later
import re, argparse, tempfile, shutil, zipfile, pathlib, os, sys, json, hashlib, subprocess, locale
from datetime import datetime
P=pathlib.Path
NAME='runasmid-dev'
FILES={'runasmid_core.py','runasmid_devices.py','runasmid_i18n.py','runasmid-dev.py','runasmid_robust.py','runasmid.svg','locale/en/LC_MESSAGES/runasmid.po','locale/en/LC_MESSAGES/runasmid.mo'}
DE=(os.getenv('LANGUAGE') or os.getenv('LC_ALL') or os.getenv('LC_MESSAGES') or os.getenv('LANG','')).startswith('de')
def msg(de,en): print(de if DE else en)
PACKAGE_FILES=FILES | {"COPYING", "BRANDING.md", "brand-dark.png", "brand-light.png", "AUTHORS.md", "THIRD-PARTY.md", "LICENSE-DOCS.md", "README.md", "CREDITS.md"}

def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def safe_tree(path):
    if path.is_symlink() or not path.is_dir(): raise ValueError('Unsafe directory: '+str(path))
    for p in path.rglob('*'):
        if p.is_symlink() or not (p.is_file() or p.is_dir()): raise ValueError('Unsafe entry: '+str(p))

def manifest(path):
    safe_tree(path)
    return {str(p.relative_to(path)): digest(p) for p in path.rglob('*') if p.is_file()}

def new_backup_directory(root):
    stamp=datetime.now().strftime('%y%m%d_%H%M%S')
    n=0
    while True:
        dest=root/('backup-'+stamp+(f'_{n:02d}' if n else ''))
        try:
            dest.mkdir(mode=0o700)
            return dest
        except FileExistsError:
            n+=1

def backup_choices(root):
    def key(p):
        match=re.fullmatch(r'backup-(\d{6}_\d{6})(?:_(\d+))?',p.name)
        if match:
            try:
                return (datetime.strptime(match[1],'%y%m%d_%H%M%S').timestamp(),int(match[2] or 0),p.name)
            except ValueError:
                pass
        try:
            return ((p/'manifest.json').stat().st_mtime,0,p.name)
        except OSError:
            return (p.stat().st_mtime,0,p.name)
    return sorted((p for p in root.glob('backup-*') if not p.is_symlink() and p.is_dir()),key=key)

def backup(root):
    target=root/'plug-ins'/NAME
    if not target.exists(): return None
    expected=manifest(target)
    dest=new_backup_directory(root)
    shutil.copytree(target,dest/NAME)
    if manifest(dest/NAME)!=expected: raise ValueError('Backup verification failed')
    (dest/'manifest.json').write_text(json.dumps(expected))
    sync_tree(dest); syncdir(root)
    return dest

def paths(root):
    parent=root/'plug-ins'
    for p in (root,parent,parent/NAME):
        if p.is_symlink(): raise ValueError('Symlink: '+str(p))
    parent.mkdir(parents=True,exist_ok=True)
    return parent/NAME

def syncdir(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)

def sync_tree(p):
    safe_tree(p)
    for f in p.rglob('*'):
        if f.is_file():
            with f.open('rb') as h: os.fsync(h.fileno())
    for d in sorted((f for f in p.rglob('*') if f.is_dir()),key=lambda f:len(f.parts),reverse=True): syncdir(d)
    syncdir(p)

def recover(root):
    target=paths(root); old=root/'runasmid-pending-old'; journal=root/'runasmid-transaction.json'
    if journal.is_symlink() or old.is_symlink(): raise ValueError('Unsafe recovery path')
    if not journal.exists():
        if old.exists(): raise ValueError('Legacy pending recovery: manual inspection required')
        return False
    data=json.loads(journal.read_text()); before=data['before']; after=data['after']
    current=manifest(target) if target.exists() else None
    if current==after:
        # Completed change: retain new state. Old copy may already be partly cleaned.
        if old.exists(): safe_tree(old); shutil.rmtree(old)
    elif current==before and not old.exists(): pass
    elif current is None and old.exists() and manifest(old)==before:
        old.rename(target)
    else: raise ValueError('Ambiguous recovery state; no changes made')
    syncdir(target.parent); syncdir(root); journal.unlink(); syncdir(root)
    return True

def commit(root, stage, target):
    old=root/'runasmid-pending-old'; journal=root/'runasmid-transaction.json'
    if any(p.exists() or p.is_symlink() for p in (old,journal)): raise ValueError('Pending recovery')
    before=manifest(target) if target.exists() else None
    after=manifest(stage) if stage is not None else None
    if target.exists(): sync_tree(target)
    if stage is not None: sync_tree(stage); syncdir(stage.parent)
    with journal.open('x') as f:
        json.dump({'before':before,'after':after},f); f.flush(); os.fsync(f.fileno())
    syncdir(root)
    try:
        if target.exists(): target.rename(old); syncdir(target.parent); syncdir(root)
        if stage is not None: stage.rename(target); syncdir(target.parent); syncdir(stage.parent)
    except BaseException:
        recover(root); raise
    recover(root)

def install(root, archive):
    target=paths(root)
    with zipfile.ZipFile(archive) as z:
        names=[n for n in z.namelist() if not n.endswith('/')]
        if len(names)!=len(PACKAGE_FILES) or set(names)!={NAME+'/'+f for f in PACKAGE_FILES}: raise ValueError('Unexpected package contents')
        if z.testzip(): raise ValueError('Corrupt ZIP')
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            stage=P(tmp)/NAME; stage.mkdir()
            if target.exists():
                safe_tree(target); shutil.copytree(target,stage,dirs_exist_ok=True)
            for f in PACKAGE_FILES:
                p=stage/f; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(z.read(NAME+'/'+f))
            (stage/'runasmid-dev.py').chmod(0o755)
            backup(root)
            commit(root,stage,target)
    return target

def uninstall(root):
    target=paths(root)
    if not target.exists(): return None
    b=backup(root); commit(root,None,target); return b

def restore(root,b):
    target=paths(root)
    if target.exists(): raise ValueError('Target already exists')
    safe_tree(b)
    expected=json.loads((b/'manifest.json').read_text())
    if manifest(b/NAME)!=expected or not FILES.issubset(expected): raise ValueError('Invalid backup')
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage=P(tmp)/NAME; shutil.copytree(b/NAME,stage)
        if manifest(stage)!=expected: raise ValueError('Restore verification failed')
        commit(root,stage,target)

def test(archive):
    with tempfile.TemporaryDirectory(prefix='runasmid-installer-test-') as tmp:
        root=P(tmp); stable=root/'plug-ins'/'scannen'; stable.mkdir(parents=True); (stable/'sentinel').write_text('stable')
        t=install(root,archive)
        with zipfile.ZipFile(archive) as z:
            assert all(t.joinpath(f).read_bytes()==z.read(NAME+'/'+f) for f in PACKAGE_FILES)
        assert os.access(t/'runasmid-dev.py',os.X_OK)
        msg('OK 1: Erstinstallation, unveränderte Dateien, Ausführungsrecht','OK 1: Fresh install, unchanged files, executable')
        settings=t/'settings.json'; settings.write_text(json.dumps({'calibration':[1.6,3.0],'device_profiles':{'Loki':{'saved_frame':[0,0,1,1]}}})); original=settings.read_bytes()
        (t/'runasmid_core.py').write_text('# simulated older version')
        install(root,archive); assert settings.read_bytes()==original
        assert any((b/NAME/'runasmid_core.py').read_text()=='# simulated older version' for b in root.glob('backup-*'))
        msg('OK 2: Update, Sicherung und Einstellungserhalt','OK 2: Update, backup and settings preserved')
        before=digest(t/'runasmid_core.py'); bad=root/'bad.zip'
        with zipfile.ZipFile(bad,'w') as z: z.writestr('../escape','bad')
        try: install(root,bad)
        except ValueError: pass
        else: raise AssertionError('Invalid ZIP accepted')
        assert digest(t/'runasmid_core.py')==before
        msg('OK 3: Ungültiges Paket abgewiesen','OK 3: Invalid package rejected')
        b=uninstall(root); assert not t.exists(); assert (b/NAME/'settings.json').read_bytes()==original
        msg('OK 4: Deinstallation mit Datensicherung','OK 4: Uninstall with backup')
        restore(root,b); assert settings.read_bytes()==original and digest(t/'runasmid_core.py')==before
        msg('OK 5: Wiederherstellung','OK 5: Restore')
        assert (stable/'sentinel').read_text()=='stable'
        msg('OK 6: Parallele stabile Installation unverändert','OK 6: Parallel stable installation unchanged')
    msg('6/6 Tests bestanden. Temporäre Testumgebung entfernt.','6/6 tests passed. Temporary test environment removed.')

def probe():
    for name in ('gimp','scanimage','python3'):
        p=shutil.which(name); print(f'{name}: {p or "NOT FOUND"}')
        if p:
            try: print(subprocess.run([p,'--version'],capture_output=True,text=True,timeout=10).stdout.strip())
            except (OSError,subprocess.TimeoutExpired) as e: print(e)
    config=P(os.getenv('XDG_CONFIG_HOME') or P.home()/'.config')/'GIMP'
    print('GIMP config:',config)
    if config.is_dir():
        for p in sorted(config.iterdir()):
            if p.is_dir(): print('  ',p)

def dependencies():
    checks=[]
    def record(name, ok, detail):
        checks.append(ok); print(f'{"OK" if ok else "FAIL"}: {name}: {detail}')
    def command(name, argv, validate=lambda out: True):
        try:
            r=subprocess.run(argv,capture_output=True,text=True,timeout=15)
            out=(r.stdout+r.stderr).strip()
            record(name,r.returncode==0 and validate(out),out or str(r.returncode))
        except (OSError,subprocess.TimeoutExpired) as e: record(name,False,str(e))
    import re
    command('GIMP 3.x',['gimp','--version'],lambda out: bool(re.search(r'\b3\.\d+\.\d+',out)))
    command('SANE',['scanimage','--version'])
    python='/usr/bin/python3'
    command('Plug-in Python',[python,'-c','import sys, fcntl, gettext, concurrent.futures, urllib.request, xml.etree.ElementTree; print(sys.version.split()[0])'])
    for namespace, version in [('Gimp','3.0'),('GimpUi','3.0'),('Gtk','3.0'),('Gio','2.0'),('GLib','2.0'),('GObject','2.0'),('Gdk','3.0'),('GdkPixbuf','2.0'),('Pango','1.0')]:
        command(namespace,[python,'-c',f"import gi; gi.require_version({namespace!r},{version!r}); from gi.repository import {namespace}; print({version!r})"])
    msg(f'Abhängigkeiten: {sum(checks)}/{len(checks)} bestanden.',f'Dependencies: {sum(checks)}/{len(checks)} passed.')
    return all(checks)

def tr(de,en): return de if DE else en

def detect():
    r=subprocess.run(['gimp','--version'],capture_output=True,text=True,timeout=10)
    m=re.search(r'\b(3\.\d+)\.\d+',r.stdout+r.stderr)
    if r.returncode or not m: raise ValueError(tr('GIMP 3 nicht erkannt','GIMP 3 not detected'))
    return P(os.getenv('XDG_CONFIG_HOME') or P.home()/'.config')/'GIMP'/m.group(1)

def menu(root, archive, actual, live=False):
    target=root/'plug-ins'/NAME
    while True:
        print('\nRÚNASMID SCAN | Installer Dev 5.1 | Forged in Code')
        msg('ECHTE INSTALLATION' if live else 'SIMULATION – keine echte Installation','LIVE INSTALLATION' if live else 'SIMULATION – no real installation')
        print(tr('Erkanntes GIMP-Ziel: ','Detected GIMP destination: ')+str(actual))
        print(tr('Aktionsziel: ','Action destination: ')+str(target))
        msg('1 Installieren | 2 Aktualisieren | 3 Deinstallieren','1 Install | 2 Update | 3 Uninstall')
        msg('4 Sicherung wiederherstellen | 5 Systemprüfung | 0 Beenden','4 Restore backup | 5 System check | 0 Exit')
        choice=input(tr('Auswahl: ','Choice: ')).strip()
        if choice=='0': return
        if choice=='5': probe(); dependencies(); continue
        if choice not in ('1','2','3','4'): msg('Ungültige Auswahl','Invalid choice'); continue
        if (choice in ('1','4') and target.exists()) or (choice in ('2','3') and not target.exists()):
            msg('Aktion im aktuellen Installationszustand nicht möglich.','Action unavailable in current installation state.'); continue
        b=None
        if choice=='4':
            backups=backup_choices(root)
            if not backups: msg('Keine Sicherung vorhanden.','No backups available.'); continue
            for i,b in enumerate(backups,1): print(i,b.name)
            n=input(tr('Sicherungsnummer (0 = zurück): ','Backup number (0 = back): ')).strip()
            if not n.isdecimal() or not 1<=int(n)<=len(backups): continue
            b=backups[int(n)-1]
        print(tr('Geplante Aktion: ','Planned action: ')+choice+' → '+str(target))
        if input(tr('Ausführen? [j/N]: ','Proceed? [y/N]: ')).strip().lower()!=tr('j','y'):
            msg('Abgebrochen.','Cancelled.'); continue
        try:
            if live:
                ensure_closed()
                if choice in ('1','2') and not dependencies(): raise ValueError('Dependencies missing')
            if choice in ('1','2'): install(root,archive)
            elif choice=='3': print(uninstall(root))
            else: restore(root,b)
            msg('Aktion erfolgreich.','Action successful.')
        except Exception as e: print('ERROR:',e)

def ensure_closed():
    for p in P('/proc').glob('[0-9]*/comm'):
        try: name=p.read_text().strip()
        except (OSError, PermissionError): continue
        if name=='gimp' or name.startswith('gimp-'): raise ValueError('GIMP must be closed')

