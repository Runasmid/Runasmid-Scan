# Copyright (C) 2026 Arne Otto
# SPDX-License-Identifier: GPL-3.0-or-later
import os, stat, fcntl, contextlib
import runasmid_installer_dev51 as core
@contextlib.contextmanager
def locked(root):
    if os.geteuid()==0: raise ValueError('Do not run as root')
    if root != core.detect() or not root.is_dir() or root.resolve()!=root.absolute(): raise ValueError('Unsafe or changed GIMP configuration')
    core.ensure_closed()
    fd=os.open(root/'runasmid-installer.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode): raise ValueError('Unsafe lock file')
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        core.ensure_closed()
        yield
    finally: os.close(fd)
def execute(root,k,archive,backup=None,live=False):
    with (locked(root) if live else contextlib.nullcontext()):
        if k=='recover':
            print(core.tr('Transaktion wiederhergestellt.','Transaction recovered.') if core.recover(root) else core.tr('Keine offene Transaktion.','No pending transaction.')); return
        if any(p.exists() or p.is_symlink() for p in (root/'runasmid-transaction.json',root/'runasmid-pending-old')): raise ValueError(core.tr('Zuerst Wiederherstellung ausführen.','Run recovery first.'))
        target=root/'plug-ins'/core.NAME
        if target.exists() != (k in ('update','uninstall')): raise ValueError('Installation state changed')
        if live and k in ('install','update') and not core.dependencies(): raise ValueError('Dependencies missing')
        if live: core.ensure_closed()
        if k in ('install','update'): print(core.install(root,archive))
        elif k=='uninstall': print(core.uninstall(root))
        elif k=='restore': core.restore(root,backup)
        else: raise ValueError('Unknown action')
