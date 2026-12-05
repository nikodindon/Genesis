"""Best-effort removal of recognizable credentials from memory input."""

import re

_SECRETS = re.compile(
    r"(?im)(\b(?:[\w-]*(?:api[_ -]?key|password|passwd|secret)|"
    r"(?:access|refresh|id)[_ -]?token|authorization)\s*[:=]\s*)[^\r\n]+"
    r"|\bBearer\s+[^\s,;]+"
    r"|\b(?:sk-[\w-]{12,}|gh[pousr]_[\w]{12,}|github_pat_[\w]{12,}|"
    r"eyJ[\w-]+\.[\w-]+\.[\w-]+)\b"
    r"|(?<=://)[^\s/@:]+:[^\s/@]+@"
    r"|[?&](?:code|token|key)=[^\s&#]+"
    r"|-----BEGIN [^-\r\n]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-\r\n]*PRIVATE KEY-----|\Z)"
)


def redact(text: str) -> str:
    return _SECRETS.sub(lambda match: (match[1] or "") + "[REDACTED]", text)
