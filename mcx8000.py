"""Native export integration boundary. No guessed formats are written."""
class NativeExportUnavailable(RuntimeError): pass

class MCX8000Exporter:
    available=False
    def export(self,*args,**kwargs):
        raise NativeExportUnavailable('MCX8000-Nativexport ist erst nach Analyse eines echten DENONDJ2-Referenzexports verfügbar.')
