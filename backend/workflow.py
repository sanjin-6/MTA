import hashlib
import json
from typing import Any


def analysis_fingerprint(
    rcm_identity: tuple[Any, ...] | None,
    transcript_rows: list[dict[str, Any]],
) -> str:
    payload = json.dumps(
        {"rcm_identity": rcm_identity, "transcript_rows": transcript_rows},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
