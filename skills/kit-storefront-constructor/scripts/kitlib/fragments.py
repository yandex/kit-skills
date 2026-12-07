"""Offline source-CAS fragment workspaces and compact current dependency graphs."""

from __future__ import annotations

import hashlib

from kitlib import templates
from kitlib.common import UsageError, canonical_json, require_mapping

LIVE_WARNING = (
    "LIVE shared-fragment write: immediately changes the current storefront without a preview "
    "for the listed dependent fragments, templates and placements, including hidden sections. "
    "Fragments have no version history or content-version rollback. "
    "Confirmation for a temporary preview template does not authorize this write."
)


def digest(value):
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def graph(value, root, kind):
    """Tolerate future response fields, but never expose code bodies in a graph."""
    value = require_mapping(value, "Fragment graph")

    def dependency(item):
        item = require_mapping(item, "Fragment dependency")
        result = {key: item.get(key) for key in ("id", "title", "function", "updated_at")}
        result["id"] = templates.ids([result["id"]])[0]
        if any(not isinstance(result[key], str) for key in ("title", "function", "updated_at")):
            raise UsageError("Fragment dependency metadata is incomplete.")
        result["imports"] = sorted(templates.ids(item.get("imports")))
        return result

    result = {"fragment": dependency(value.get("fragment"))}
    if result["fragment"]["id"] != root:
        raise UsageError("Fragment graph returned another root.")
    nodes = value.get("fragments")
    if not isinstance(nodes, list):
        raise UsageError("Fragment graph.fragments must be an array.")
    result["fragments"] = sorted((dependency(item) for item in nodes), key=lambda item: item["id"])
    identifiers = [root] + [item["id"] for item in result["fragments"]]
    if len(set(identifiers)) != len(identifiers):
        raise UsageError("Fragment graph nodes must be unique.")
    if kind == "usage":
        consumers = value.get("templates")
        placements = value.get("placements")
        if not isinstance(consumers, list) or not isinstance(placements, list):
            raise UsageError("Fragment usage requires templates and placements arrays.")
        result["templates"] = []
        for item in consumers:
            item = require_mapping(item, "Consumer template")
            identifier = templates.ids([item.get("id")])[0]
            if not isinstance(item.get("title"), str):
                raise UsageError("Consumer template.title must be a string.")
            result["templates"].append(
                {
                    "id": identifier,
                    "title": item["title"],
                    "used_fragments": sorted(templates.ids(item.get("used_fragments"))),
                }
            )
        result["templates"].sort(key=lambda item: item["id"])
        result["placements"] = []
        for item in placements:
            item = require_mapping(item, "Consumer placement")
            projected = {key: templates.ids([item.get(key)])[0] for key in ("page_id", "section_id", "template_id")}
            for key in ("page_title", "status"):
                if not isinstance(item.get(key), str):
                    raise UsageError(f"Consumer placement.{key} must be a string.")
                projected[key] = item[key]
            if "page_alias" in item:
                if item["page_alias"] is not None and not isinstance(item["page_alias"], str):
                    raise UsageError("Consumer placement.page_alias must be a string or null.")
                projected["page_alias"] = item["page_alias"]
            result["placements"].append(projected)
        result["placements"].sort(key=lambda item: (item["page_id"], item["section_id"], item["template_id"]))
    return result


def impact(value):
    """Code timestamps belong to CAS, not to the consumer-set consent comparison."""
    return {
        "fragments": [
            {key: item[key] for key in ("id", "title", "function", "imports")} for item in value["fragments"]
        ],
        "templates": value["templates"],
        "placements": value["placements"],
    }


def merged_impact(graphs):
    unique = {"fragments": {}, "templates": {}, "placements": {}}
    for value in graphs.values():
        for kind, records in impact(value).items():
            for item in records:
                key = (item["page_id"], item["section_id"], item["template_id"]) if kind == "placements" else item["id"]
                unique[kind][key] = item
    result = {kind: [records[key] for key in sorted(records)] for kind, records in unique.items()}
    result["counts"] = {kind: len(records) for kind, records in result.items()}
    return result


def workspace(base_url, records, usage, selected=()):
    records = templates.fragments(records)
    source = {"fragments": records, "usage": usage}
    by_id = {item["id"]: item for item in records}
    return {
        "kind": "fragment-workspace",
        "base_url": base_url,
        "base": source,
        "base_sha256": digest(source),
        "request": {
            templates.CREATE: [],
            templates.UPDATE: [
                {key: by_id[identifier][key] for key in templates.FRAGMENT_FIELDS} for identifier in selected
            ],
            templates.DELETE: [],
        },
    }


def prepare(snapshot, base_url, bff=None, additional_fragments=()):
    snapshot = require_mapping(snapshot, "Fragment workspace")
    if snapshot.get("kind") != "fragment-workspace" or snapshot.get("base_url") != base_url:
        raise UsageError("Fragment workspace has the wrong kind or API origin.")
    source = require_mapping(snapshot.get("base"), "Fragment workspace.base")
    if digest(source) != snapshot.get("base_sha256"):
        raise UsageError("Fragment workspace.base was modified; pull a new snapshot.")
    existing = {item["id"]: item for item in templates.fragments(source.get("fragments"))}
    catalog = {**existing, **{item["id"]: item for item in templates.fragments(list(additional_fragments))}}
    usage = require_mapping(source.get("usage"), "Fragment workspace.base.usage")
    request = require_mapping(snapshot.get("request"), "Fragment batch")
    if request.keys() - set(templates.FRAGMENT_OPERATIONS):
        raise UsageError("Fragment batch has unsupported fields.")
    body = {}
    touched = set()
    for operation in templates.FRAGMENT_OPERATIONS:
        values = request.get(operation, [])
        if not isinstance(values, list):
            raise UsageError(f"Fragment batch.{operation} must be an array.")
        body[operation] = []
        for raw in values:
            raw = require_mapping(raw, "Fragment batch item")
            identifier = templates.ids([raw.get("id")])[0]
            if identifier in touched:
                raise UsageError("A fragment ID may occur only once across batch operations.")
            touched.add(identifier)
            if operation == templates.DELETE:
                if raw.keys() - {"id", "base_updated_at"}:
                    raise UsageError("Delete accepts only id and source base_updated_at.")
                item = {"id": identifier}
            else:
                item = templates.fragment(
                    {key: value for key, value in raw.items() if key != "base_updated_at"}, request=True
                )
            if operation == templates.CREATE:
                if identifier in catalog or "base_updated_at" in raw:
                    raise UsageError("Create requires a new fragment ID without base_updated_at.")
            else:
                if identifier not in existing or identifier not in usage:
                    raise UsageError(f"Pull fragment {identifier} and its usage before updating or deleting it.")
                timestamp = existing[identifier].get("updated_at")
                if not isinstance(timestamp, str) or not timestamp:
                    raise UsageError("Pulled fragment lacks updated_at; pull a new snapshot.")
                if "base_updated_at" in raw and raw["base_updated_at"] != timestamp:
                    raise UsageError("base_updated_at must match the pulled source timestamp.")
                item["base_updated_at"] = timestamp
                graph(usage[identifier], identifier, "usage")
            body[operation].append(item)
    if not touched:
        raise UsageError("Fragment batch must contain at least one operation.")
    diff = {
        operation: [{key: value for key, value in item.items() if key != "base_updated_at"} for item in body[operation]]
        for operation in templates.UPSERT_OPERATIONS
    }
    diff[templates.DELETE] = [item["id"] for item in body[templates.DELETE]]
    # Validate complete result and each fragment in its own import/schema scope.
    available = templates.resulting_fragments({"fragments_diff": diff}, list(catalog.values()))
    owned_ids = (set(existing) | touched) - set(diff[templates.DELETE])
    templates.reachable_fragments(sorted(owned_ids), available)
    templates.validate_dependencies({"json_schema": "{}", "fragments_diff": diff}, list(catalog.values()), bff)
    changed_ids = [item["id"] for operation in (templates.UPDATE, templates.DELETE) for item in body[operation]]
    plan = {
        "operation": "POST /section-template-fragments/batch",
        templates.CREATE: [
            {key: item[key] for key in ("id", "title", "function", "imports")} for item in body[templates.CREATE]
        ],
        templates.UPDATE: [
            {key: item[key] for key in ("id", "title", "function", "imports", "base_updated_at")}
            for item in body[templates.UPDATE]
        ],
        templates.DELETE: body[templates.DELETE],
        "impact": merged_impact(
            {identifier: graph(usage[identifier], identifier, "usage") for identifier in changed_ids}
        ),
        "usage_sha256": {
            identifier: digest(impact(graph(usage[identifier], identifier, "usage"))) for identifier in changed_ids
        },
        "warning": LIVE_WARNING,
        "concurrency": "Source timestamps guard fragment code only; consumers may be added after the usage recheck.",
    }
    return body, plan


def check_limits(body, limits):
    templates.check_size(body, limits)
    for item in body.get(templates.CREATE, []):
        templates.check_size(item, limits, create=True)
