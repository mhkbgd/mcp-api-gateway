"""Glob matching for tool names and OpenAPI path templates.

Path globs work on '/'-separated segments of the *path template* (e.g. `/pet/{petId}`):
  `*`   matches exactly one segment (also usable inside a segment: `/v1/*cast`)
  `**`  matches zero or more segments
"""

from __future__ import annotations

from fnmatch import fnmatchcase
from functools import lru_cache


def name_glob_match(pattern: str, value: str) -> bool:
    return fnmatchcase(value, pattern)


def _split(path: str) -> tuple[str, ...]:
    return tuple(s for s in path.split("/") if s != "")


@lru_cache(maxsize=4096)
def path_glob_match(pattern: str, path: str) -> bool:
    return _match(_split(pattern), _split(path))


def _match(pat: tuple[str, ...], segs: tuple[str, ...]) -> bool:
    if not pat:
        return not segs
    head, rest = pat[0], pat[1:]
    if head == "**":
        # zero or more segments
        return any(_match(rest, segs[i:]) for i in range(len(segs) + 1))
    if not segs:
        return False
    if head == "*" or fnmatchcase(segs[0], head):
        return _match(rest, segs[1:])
    return False


def method_match(pattern: str, method: str) -> bool:
    return pattern == "*" or pattern.upper() == method.upper()
