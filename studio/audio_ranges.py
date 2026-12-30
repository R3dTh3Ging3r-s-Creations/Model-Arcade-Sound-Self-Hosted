"""Single bounded byte ranges for immutable authenticated audio responses."""

from dataclasses import dataclass
import re

_RANGE = re.compile(r"bytes=([0-9]{0,20})-([0-9]{0,20})", re.ASCII)


class UnsatisfiableRange(ValueError):
    """No portion of the selected representation can be served for the request."""


@dataclass(frozen=True, slots=True)
class ByteRange:
    start: int
    stop: int  # Exclusive.
    total: int
    partial: bool

    @property
    def length(self):
        return self.stop-self.start

    @property
    def content_range(self):
        return f"bytes {self.start}-{self.stop-1}/{self.total}" if self.partial else None


def audio_range(header, total):
    """Accept one explicit, open-ended, or suffix range. Do not buffer the result."""
    if type(total) is not int or total <= 0:
        raise UnsatisfiableRange("Audio has no bytes")
    if header is None:
        return ByteRange(0,total,total,False)
    match = _RANGE.fullmatch(header.strip())
    if not match or not any(match.groups()):
        raise UnsatisfiableRange("Expected one byte range")
    first,last = match.groups()
    if first:
        start = int(first)
        stop = min(total,int(last)+1) if last else total
    else:
        start,stop = max(0,total-int(last)),total
    if start >= stop:
        raise UnsatisfiableRange("Byte range does not overlap audio")
    return ByteRange(start,stop,total,True)
