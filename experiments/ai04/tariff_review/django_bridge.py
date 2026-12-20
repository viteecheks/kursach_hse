"""Optional adapter for the existing catalog registry. All timestamps are Unix seconds."""
from datetime import datetime, timezone

from .jobs import OPS


class CatalogGate:
    def allowed(self,source,ops,observed,now):
        from apps.catalog.permissions import DOCUMENT,Op,permitted_ids
        required=frozenset((*DOCUMENT,Op.IMPORT_RESULT,Op.RESULT))
        if required!=OPS or ops!=required:
            return False
        def utc(stamp):
            return datetime.fromtimestamp(stamp,timezone.utc)
        return permitted_ids(utc(now),required,observed_at=utc(observed)).filter(source_id=source).exists()
