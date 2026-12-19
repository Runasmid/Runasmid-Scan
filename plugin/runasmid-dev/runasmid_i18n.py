# Copyright (C) 2026 Arne Otto
# SPDX-License-Identifier: GPL-3.0-or-later
import gettext, locale, os
from pathlib import Path

def language():
    override = os.environ.get('RUNASMID_LANG', '').strip().lower()
    if override in ('de', 'en'):
        return override
    value = os.environ.get('LANGUAGE') or os.environ.get('LC_ALL') or os.environ.get('LC_MESSAGES') or os.environ.get('LANG') or ''
    return 'de' if value.split(':')[0].lower().startswith('de') else 'en'

LANG = language()
try:
    _ = gettext.translation('runasmid', localedir=Path(__file__).parent / 'locale', languages=[LANG], fallback=False).gettext if LANG != 'de' else gettext.NullTranslations().gettext
except (OSError, ValueError, EOFError, UnicodeError, IndexError, LookupError, __import__('struct').error):
    # The source strings are German; a damaged catalog must not prevent startup.
    _ = gettext.NullTranslations().gettext

def number(value, digits):
    text = f'{value:.{digits}f}'
    return text.replace('.', ',') if LANG == 'de' else text
