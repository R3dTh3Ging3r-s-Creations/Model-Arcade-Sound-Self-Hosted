"""Internal in-process publication scope for the existing reserved lane.

Kept independent of platform-specific native launch code so ordinary Store
users and legacy workers remain unchanged.
"""
from contextlib import contextmanager
from contextvars import ContextVar

_RESERVED = ContextVar("studio_reserved_publication_guard", default=None)


@contextmanager
def reserved_publication_scope(guard):
    if not callable(guard) or _RESERVED.get() is not None:
        raise ValueError("One internal reserved publication guard required")
    token=_RESERVED.set(guard)
    try:
        yield
    finally:
        _RESERVED.reset(token)


def resolve_publication_guard(explicit):
    reserved=_RESERVED.get()
    if explicit is not None and reserved is not None and explicit is not reserved:
        raise ValueError("Unexpected conflicting publication scope")
    return explicit if explicit is not None else reserved
