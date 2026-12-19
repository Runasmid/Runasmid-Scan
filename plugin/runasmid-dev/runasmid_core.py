# Copyright (C) 2026 Arne Otto
# SPDX-License-Identifier: GPL-3.0-or-later
from runasmid_i18n import _, number
import math, re
from pathlib import Path
NUM=r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
def options(raw):
    out={}
    for line in raw.splitlines():
        m=re.match(r'^\s+(-{1,2}[\w-]+)(.*?)\s+\[([^\]]*)\]\s*$',line)
        if not m: continue
        key,c,d=m.groups(); c=c.strip(); active=d!='inactive'
        o={'constraint':c,'current':d,'active':active}
        if active:
            r=re.fullmatch(fr'({NUM})\.\.({NUM})([a-zA-Z%]*)(?:\s+\(in steps of ({NUM})\))?',c)
            if r:
                lo,hi,unit,step=r.groups(); lo,hi=float(lo),float(hi); step=float(step) if step else None
                if lo<=hi and (step is None or step>0): o.update(kind='range',minimum=lo,maximum=hi,unit=unit,step=step)
            elif c=='[=(yes|no)]': o.update(kind='boolean',choices=['yes','no'])
            elif '|' in c:
                vals=c.split('|'); unit=''
                if key=='--resolution' and vals[-1].endswith('dpi'): vals[-1]=vals[-1][:-3]; unit='dpi'
                o.update(kind='choices',choices=vals,unit=unit)
            else: o.update(kind='other')
        out[key]=o
    return out
def snap(v, o, down=False):
    lo, hi, step = o['minimum'], o['maximum'], o.get('step')
    v=max(lo,min(hi,v))
    if step:
        n=(v-lo)/step
        v=lo+(math.floor(n+1e-9) if down else math.floor(n+.5))*step
        v=min(v,lo+math.floor((hi-lo)/step+1e-9)*step)
    return round(v,6)

def header(path):
    with path.open('rb') as f:
        def token():
            b=f.read(1)
            while b and (b.isspace() or b==b'#'):
                if b==b'#': f.readline()
                b=f.read(1)
            t=b
            while b and not b.isspace():
                b=f.read(1)
                if b and not b.isspace(): t+=b
            return t
        magic=token().decode(); w=int(token()); h=int(token()); maximum=1 if magic=='P4' else int(token())
        if magic not in ('P4','P5','P6') or min(w,h,maximum)<=0 or maximum>65535: raise ValueError(_('Ungültiger PNM-Header'))
        expected=((w+7)//8*h if magic=='P4' else w*h*(3 if magic=='P6' else 1)*(2 if maximum>255 else 1))
        actual=path.stat().st_size-f.tell()
        if actual!=expected: raise ValueError(f'Pixeldaten: {actual} statt {expected} Bytes')
        return dict(format=magic,width=w,height=h,maxval=maximum,payload=actual)
def geometry(opts, frame, cal):
    x,y,w,h=frame
    if not all(math.isfinite(v) for v in frame) or min(x,y)<0 or min(w,h)<=0 or x+w>1+1e-9 or y+h>1+1e-9: raise ValueError(_('Ungültiger Rahmen'))
    result={}
    for p,s,a,b,offset in [('-l','-x',x,w,cal['x']),('-t','-y',y,h,cal['y'])]:
        po,so=opts[p],opts[s]
        if any(not o.get('active') or o.get('kind')!='range' or o.get('unit')!='mm' for o in (po,so)) or po['minimum']!=0 or not math.isfinite(offset): raise ValueError(_('Nicht unterstützte Geometrie'))
        total=so['maximum']; length=snap(total*b,so)
        if length<=0 or total*b<so['minimum']: raise ValueError(_('Ausschnitt zu klein'))
        start=snap(min(max(0,total*a+(0 if b==1 else offset)),total-length),po,True)
        if start+length>total+1e-6: raise ValueError(_('Ausschnitt außerhalb der Fläche'))
        result[p]=start; result[s]=length
    return result

def dpi_argument(dpi):
    if not math.isfinite(dpi) or dpi <= 0:
        raise ValueError(_('Ungültige Auflösung'))
    return str(int(dpi)) if float(dpi).is_integer() else str(dpi)


def edge_plan(g, opts, dpi, device, source):
    # Only the measured device/backend and flatbed resolutions.
    if not (re.fullmatch(r'airscan:e\d+:Brother MFC-L3710CW series', device, re.I) and source == 'Flatbed' and dpi in (100,200,300,600)):
        return g, None
    if opts['-x'].get('step') or opts['-l'].get('step'):
        return g, None
    width = round(g['-x'] * dpi / 25.4)
    if width < 1: return g, None
    extended = (width // 16 + 2) * 16
    mm = round(extended * 25.4 / dpi, 6)
    # Leave a conservative 4 mm guard at the right edge; do not shift selection.
    if g['-l'] + mm > opts['-x']['maximum'] - 4:
        return g, None
    return dict(g, **{'-x':mm}), (width, extended)

def crop_right(path, plan, cancelled):
    import os, tempfile
    if plan is None or cancelled.is_set(): return
    target, expected = plan
    info = header(Path(path))
    w,h = info['width'],info['height']
    if w != expected or info['format'] not in ('P5','P6') or info['maxval'] != 255:
        raise ValueError(_('Randkorrektur: unerwartetes Scanformat oder Bildbreite.'))
    channels = 3 if info['format']=='P6' else 1
    fd,tmp = tempfile.mkstemp(dir=str(Path(path).parent))
    try:
        with os.fdopen(fd,'wb') as out, open(path,'rb') as src:
            src.seek(Path(path).stat().st_size-info['payload'])
            out.write(f"{info['format']}\n{target} {h}\n255\n".encode())
            for _ in range(h):
                if cancelled.is_set(): return
                row=src.read(w*channels)
                if len(row)!=w*channels: raise ValueError(_('Unvollständige Scanzeile'))
                out.write(row[:target*channels])
        header(Path(tmp))
        if not cancelled.is_set(): os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def device_parameters(opts):
    r=opts.get('--resolution',{})
    if r.get('kind')=='choices': resolutions=[dpi_argument(float(v)) for v in r['choices']]
    elif r.get('kind')=='range':
        resolutions=list(dict.fromkeys(dpi_argument(snap(v,r)) for v in (75,100,150,200,300,400,600,1200)))
    else: raise ValueError(_('Keine unterstützte Auflösungsoption'))
    m=opts.get('--mode',{})
    modes=[v for v in m.get('choices',[]) if v in ('Gray','Color')]
    if 'Gray' in modes: modes.append('BW')
    if not modes: raise ValueError(_('Kein unterstützter Farbmodus'))
    sources=opts.get('--source',{}).get('choices',[]) or ['__default__']
    dimensions=[opts[k]['maximum'] for k in ('-x','-y')]
    geometry(opts,(0,0,1,1),{'x':0,'y':0})
    return resolutions,modes,sources,dimensions


def software_crop_required(device, source):
    # The stock SANE eSCL backend has demonstrated inconsistent ROI geometry.
    return device.startswith('escl:') and source == 'Flatbed'

def crop_frame(path, frame, cancelled):
    import os, tempfile
    path = Path(path)
    info = header(path)
    w,h = info['width'],info['height']
    x,y,a,b = frame
    if not all(math.isfinite(v) for v in frame) or min(x,y)<0 or min(a,b)<=0 or x+a>1+1e-9 or y+b>1+1e-9:
        raise ValueError(_('Ungültiger Rahmen'))
    l,t = math.floor(x*w),math.floor(y*h)
    r,d = min(w,math.ceil((x+a)*w)),min(h,math.ceil((y+b)*h))
    if (l,t,r,d)==(0,0,w,h) or cancelled.is_set(): return
    if info['format'] not in ('P5','P6'): raise ValueError(_('Softwarezuschnitt: nicht unterstütztes Format'))
    stride=(3 if info['format']=='P6' else 1)*(2 if info['maxval']>255 else 1)
    fd,tmp=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as out, path.open('rb') as src:
            out.write(f"{info['format']}\n{r-l} {d-t}\n{info['maxval']}\n".encode())
            src.seek(path.stat().st_size-info['payload']+t*w*stride)
            for _ in range(t,d):
                if cancelled.is_set(): return
                row=src.read(w*stride)
                if len(row)!=w*stride: raise ValueError(_('Unvollständige Scanzeile'))
                out.write(row[l*stride:r*stride])
        header(Path(tmp))
        if not cancelled.is_set(): os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

PAPER_FORMATS = {'DIN A4': (210,297), 'DIN A5': (148,210), 'US-Letter': (215.9,279.4), 'US-Legal': (215.9,355.6), 'Maximaler Scanbereich': None, 'Benutzerdefiniert': None}

def supported_papers(maximum):
    if maximum is None: return list(PAPER_FORMATS)
    return [name for name,size in PAPER_FORMATS.items()
            if size is None or all(v <= m+1e-6 for v,m in zip(size,maximum))]

def paper_geometry(opts, name, custom):
    if name not in PAPER_FORMATS: raise ValueError(_('Bitte Papierformat wählen.'))
    maximum = tuple(opts.get(k,{}).get('maximum',0) for k in ('-x','-y'))
    if min(maximum)<=0: raise ValueError(_('Scanner meldet keine nutzbare Papiergeometrie.'))
    size = maximum if name == 'Maximaler Scanbereich' else custom if name == 'Benutzerdefiniert' else PAPER_FORMATS[name]
    if any(not math.isfinite(v) or v<=0 or v>m+1e-6 for v,m in zip(size,maximum)):
        raise ValueError(_('Papierformat wird vom Scanner nicht unterstützt. Bitte kleineres Format wählen.'))
    return geometry(opts,(0,0,min(1,size[0]/maximum[0]),min(1,size[1]/maximum[1])),{'x':0,'y':0})

class ScanProgress:
    """Status only; no unreliable driver percentages."""
    def __init__(self, batch=False):
        self.batch = batch
        self.pending = b''
        self.completed = 0
        self.requested = 0
        self.phase = _('Dokument wird eingelesen …')
        self.progress = None

    def feed(self, chunk, final=False):
        records = re.split(rb'[\r\n]', self.pending + chunk)
        self.pending = records.pop()
        if final:
            records.append(self.pending)
            self.pending = b''
        for record in records:
            m = re.search(rb'Scanning page (\d+)', record)
            if self.batch and m:
                self.requested = int(m[1])
                self.phase = self.batch_phase()
            m = re.search(rb'Scanned page (\d+)', record)
            if self.batch and m:
                self.completed = max(self.completed, int(m[1]))
                self.phase = self.batch_phase()
            if self.batch and self.completed and b'Document feeder out of documents' in record:
                self.phase = _('Stapelende erkannt …')

    def batch_phase(self):
        if not self.completed:
            return _('Dokumente werden gescannt …')
        if self.completed == 1:
            return _('1 Seite erfasst – Scan läuft …')
        return _('{count} Seiten erfasst – Scan läuft …').format(count=self.completed)
