"""Removes files from R2 after their database rows are gone (ADR-0036).

The rows are deleted first and committed, so a storage failure can never bring back a meeting the user already
deleted. A failure only leaves files behind, which cost space; each leftover prefix is logged so it can be cleaned
up by hand (delete everything under that prefix in the R2 dashboard).
"""

import logging

from app.core import storage

logger = logging.getLogger(__name__)


def remove(*, keys: list[str], prefixes: list[str]) -> list[str]:
    """Deletes exact keys, then everything under each prefix. Never raises. Returns the prefixes and keys that
    could not be fully cleaned, which are also logged."""
    leftovers: list[str] = []

    try:
        for start in range(0, len(keys), 1000):
            storage.delete_objects(keys[start : start + 1000])
    except Exception:  # noqa: BLE001 - the rows are already gone, so this must not become an error for the user
        logger.exception("R2 leftover: could not delete %d stored key(s), for example %s", len(keys), keys[:3])
        leftovers += keys

    for prefix in prefixes:
        try:
            storage.delete_prefix(prefix)

            # delete_objects swallows per-request errors, so look again to know the prefix is really empty.
            if storage.list_keys(prefix):
                raise RuntimeError("objects remain after delete")
        except Exception:  # noqa: BLE001
            logger.exception("R2 leftover: prefix %s still has objects and needs cleaning up by hand", prefix)
            leftovers.append(prefix)

    return leftovers
