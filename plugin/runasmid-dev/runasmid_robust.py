# Copyright (C) 2026 Arne Otto
# SPDX-License-Identifier: GPL-3.0-or-later
"""Validation of persisted device data and executable discovery."""
import math
import shutil
from runasmid_i18n import _

def scanimage_path():
    path = shutil.which('scanimage')
    if not path:
        raise RuntimeError(_('scanimage wurde nicht gefunden. Bitte SANE installieren.'))
    return path

def valid_parameters(value):
    try:
        resolutions, modes, sources, dimensions = value
        if not all(isinstance(v, (list, tuple)) and v and all(isinstance(s, str) and s for s in v) for v in (resolutions, modes, sources)):
            return False
        return (all(math.isfinite(float(v)) and float(v)>0 for v in resolutions)
                and all(v in ('Gray','Color','BW') for v in modes)
                and isinstance(dimensions,(list,tuple)) and len(dimensions)==2
                and all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in dimensions))
    except (TypeError, ValueError, OverflowError):
        return False

def clean_settings(data):
    if not isinstance(data, dict): return {}
    result = dict(data)
    profiles = result.get('device_profiles')
    result['device_profiles'] = {k:dict(v) for k,v in profiles.items() if isinstance(k,str) and isinstance(v,dict)} if isinstance(profiles,dict) else {}
    for profile in [result, *result['device_profiles'].values()]:
        for key in ('last','default','calibration'):
            if key in profile and not isinstance(profile[key],dict): profile.pop(key)
    cache = result.get('scanner_parameters')
    result['scanner_parameters'] = {k:v for k,v in cache.items() if isinstance(k,str) and valid_parameters(v)} if isinstance(cache,dict) else {}
    if not isinstance(result.get('scanner_device'),str): result.pop('scanner_device',None)
    return result
