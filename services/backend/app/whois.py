"""
Whois lookup for the pro edition.

Runs the system ``whois`` client (Debian ``whois`` package, which picks the
right regional registry and follows referrals itself) for a public IP taken
from an alert, and pulls a few key fields out of the free-form reply.
"""

import asyncio
import re

from .traceroute import validate_target

_TIMEOUT_S = 30
_MAX_RAW_BYTES = 64 * 1024
_semaphore = asyncio.Semaphore(2)

# Field names differ per registry (RIPE/APNIC/AFRINIC use RPSL, ARIN its own, LACNIC lowercase).
_FIELDS = {
    "network": ("inetnum", "inet6num", "netrange", "cidr"),
    "name": ("netname",),
    "org": ("org-name", "orgname", "owner", "descr"),
    "country": ("country",),
    "abuse": ("abuse-mailbox", "orgabuseemail"),
}
_LINE = re.compile(r"^([A-Za-z][\w-]*):\s+(.+?)\s*$")
_RIPE_ABUSE = re.compile(r"^% Abuse contact for .* is '([^']+)'", re.M)


class WhoisError(Exception):
    pass


def parse_whois(raw: str) -> dict:
    """Extract summary fields; the last occurrence wins because ARIN lists the most specific network last."""
    found: dict[str, str] = {}
    for line in raw.splitlines():
        m = _LINE.match(line)
        if m:
            found[m.group(1).lower()] = m.group(2)
    summary = {
        key: next((found[n] for n in names if n in found), None) for key, names in _FIELDS.items()
    }
    if not summary["abuse"] and (m := _RIPE_ABUSE.search(raw)):
        summary["abuse"] = m.group(1)
    return summary


async def lookup(target: str) -> dict:
    ip = str(validate_target(target))
    async with _semaphore:
        try:
            proc = await asyncio.create_subprocess_exec(
                "whois", ip, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
            )
        except FileNotFoundError:
            raise WhoisError("whois client is not installed in the backend container")
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=_TIMEOUT_S)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise WhoisError(f"whois timed out after {_TIMEOUT_S}s")
    raw = out[:_MAX_RAW_BYTES].decode(errors="replace")
    if not raw.strip():
        raise WhoisError(err.decode(errors="replace").strip() or f"whois exited with code {proc.returncode}")
    return {"target": ip, **parse_whois(raw), "raw": raw}
