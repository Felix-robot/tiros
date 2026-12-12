"""Free-form JSON from clients stays small: at most MAX_CLIENT_JSON_BYTES
(16 KB) once serialized, otherwise the request fails validation (422)."""

import json
from typing import Annotated, Any

from pydantic import AfterValidator

from app.core.config import settings


def bounded_json(value: Any) -> Any:
    encoded = json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), default=str
    ).encode("utf-8")
    if len(encoded) > settings.MAX_CLIENT_JSON_BYTES:
        raise ValueError(
            f"JSON must be at most {settings.MAX_CLIENT_JSON_BYTES} bytes when serialized"
        )
    return value


ClientJson = Annotated[dict[str, Any], AfterValidator(bounded_json)]
