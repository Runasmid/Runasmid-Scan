# Copyright (C) 2026 Arne Otto
# SPDX-License-Identifier: GPL-3.0-or-later
"""Display names and persistent discovery cache; no scan geometry changes."""
from runasmid_i18n import _, number
import re
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler
import xml.etree.ElementTree as ET

def label(device, fetch=None):
    if device == 'test:0': return _('Loki (virtueller Testscanner)')
    m = re.fullmatch(r'airscan:([ew])\d+:(.+)', device)
    if m: return f'{m[2]} (AirScan/{"eSCL" if m[1]=="e" else "WSD"})'
    if device.startswith('escl:'):
        url = device[5:]
        try:
            p = urlsplit(url)
            if p.scheme not in ('http','https') or not p.hostname or p.username or p.password: return device
            endpoint = url.rstrip('/')
            if not p.path.rstrip('/').endswith('/eSCL'): endpoint += '/eSCL'
            endpoint += '/ScannerCapabilities'
            if fetch is None:
                def fetch(u):
                    with build_opener(ProxyHandler({})).open(u,timeout=3) as r: return r.read(1024*1024)
            root = ET.fromstring(fetch(endpoint))
            model = next((e.text.strip() for e in root.iter() if e.tag.split('}')[-1]=='MakeAndModel' and e.text and e.text.strip()), 'Scanner')
            return f'{model} (SANE-eSCL · {p.netloc})'
        except Exception:
            return f'Scanner (SANE-eSCL · {url})'
    return device

def restore(saved):
    rows = saved.get('scanner_list', [])
    if not isinstance(rows,list): return []
    return [(r[0],r[1]) for r in rows if isinstance(r,list) and len(r)==2 and all(isinstance(v,str) and v for v in r) and not r[0].startswith('__')]


def visible_devices(ids, developer=False):
    return list(dict.fromkeys([v for v in ids if v and not v.startswith('test:')] + (['test:0'] if developer else [])))

def busy_error(error):
    return 'device busy' in str(error).lower()
