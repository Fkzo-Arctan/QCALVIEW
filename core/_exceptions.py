


from __future__ import annotations
import logging
import os
import traceback
from collections import defaultdict

_DEBUG_EXCEPTIONS = os.environ.get('QCALVIEW_DEBUG_EXCEPTIONS', '').strip().lower() in {'1', 'true', 'yes', 'on'}
_COUNTS = defaultdict(int)


def qcv_suppress_exception(exc, context=''):
    key = (str(context), type(exc).__name__)
    _COUNTS[key] += 1
    count = _COUNTS[key]


    should_report = (count in (1, 10, 100, 1000, 10000) or (_DEBUG_EXCEPTIONS and count <= 3))
    if not should_report:
        return None
    try:
        from qgis.core import QgsMessageLog, Qgis
        severity = getattr(getattr(Qgis, 'MessageLevel', None), 'Warning', None)
        if severity is None:
            severity = getattr(Qgis, 'Warning', 1)
        msg = f'[QCALVIEW][RECOVERED] {context}: {type(exc).__name__}: {exc} (occurrences: {count})'
        if _DEBUG_EXCEPTIONS and count <= 3:
            msg += '\n' + ''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        QgsMessageLog.logMessage(msg, 'QCALVIEW', severity)
    except Exception:
        logging.getLogger(__name__).debug('Ignored recoverable exception', exc_info=True)
    return None
