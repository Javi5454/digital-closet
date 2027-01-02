from pathlib import Path

from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import StaticFilesStorage


class VersionedStaticFilesStorage(StaticFilesStorage):
    """Add the modification time to each address, so browsers never use an old file."""

    def url(self, name):
        url = super().url(name)
        path = finders.find(name)
        return f"{url}?v={Path(path).stat().st_mtime_ns}" if path else url
