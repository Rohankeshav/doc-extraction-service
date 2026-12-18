"""Service configuration, read from environment variables (12-factor style).

| Variable                      | Default  | Meaning                                         |
|-------------------------------|----------|-------------------------------------------------|
| DOCEXTRACT_EXTRACTOR          | claude   | "claude", or "keyword" (rules, no API key)       |
| DOCEXTRACT_REVIEW_THRESHOLD   | 0.8      | fields below this confidence need human review   |
| DOCEXTRACT_MAX_UPLOAD_MB      | 10       | larger uploads are rejected with 413             |
| DOCEXTRACT_MAX_PAGES          | 5        | PDF pages beyond this are ignored                |
"""

import os
from dataclasses import dataclass

EXTRACTORS = ("claude", "keyword")


@dataclass(frozen=True)
class Settings:
    extractor: str = "claude"
    review_threshold: float = 0.8
    max_upload_mb: float = 10
    max_pages: int = 5

    @classmethod
    def from_env(cls) -> "Settings":
        settings = cls(
            extractor=os.environ.get("DOCEXTRACT_EXTRACTOR", cls.extractor),
            review_threshold=float(
                os.environ.get("DOCEXTRACT_REVIEW_THRESHOLD", cls.review_threshold)
            ),
            max_upload_mb=float(os.environ.get("DOCEXTRACT_MAX_UPLOAD_MB", cls.max_upload_mb)),
            max_pages=int(os.environ.get("DOCEXTRACT_MAX_PAGES", cls.max_pages)),
        )
        if settings.extractor not in EXTRACTORS:
            raise ValueError(
                f"DOCEXTRACT_EXTRACTOR must be one of {EXTRACTORS}, got {settings.extractor!r}"
            )
        return settings

    @property
    def max_upload_bytes(self) -> int:
        return int(self.max_upload_mb * 1024 * 1024)
