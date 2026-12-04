"""Compact constructor transport; workspace editing keeps the inline settings shape."""

from __future__ import annotations

import copy

from kitlib.common import UsageError, require_mapping, validate_content, validated_pages

SHARED_FIELDS = ("widget", "settings", "template_id")


def expand(value: object) -> dict[str, object]:
    content = copy.deepcopy(validate_content(value, "Constructor"))
    settings = content.pop("settings", None)
    if not isinstance(settings, list):
        raise UsageError("Compact constructor.settings must be an array.")
    by_id = {}
    for item in settings:
        item = require_mapping(item, "Constructor.settings item")
        identifier = item.get("id")
        if not isinstance(identifier, str) or identifier in by_id:
            raise UsageError("Constructor.settings must have unique string ids.")
        if not isinstance(item.get("widget"), str):
            raise UsageError("Constructor.settings item.widget must be a string.")
        by_id[identifier] = item
    for page in validated_pages(content):
        for section in page["layout"]:
            section = require_mapping(section, "Constructor layout section")
            shared = by_id.get(section.get("id"))
            if shared is None:
                raise UsageError(f"Missing shared settings for section {section.get('id')}.")
            for field in SHARED_FIELDS:
                if field in shared:
                    section[field] = copy.deepcopy(shared[field])
    return content


def pack_pages(pages: list[dict[str, object]]) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    packed = copy.deepcopy(pages)
    by_id = {}
    for page in packed:
        for section in page["layout"]:
            shared = {"id": section["id"]}
            for field in SHARED_FIELDS:
                if field in section:
                    shared[field] = section.pop(field)
            previous = by_id.setdefault(section["id"], shared)
            if previous != shared:
                raise UsageError(f"Shared settings diverge for section {section['id']}.")
    return packed, list(by_id.values())
