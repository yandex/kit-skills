"""Offline validation and plans for templates and their shared fragments."""

from __future__ import annotations

import json
import uuid

from kitlib import schema as schema_engine
from kitlib.common import DEFINITION_REF_PREFIX, PARTIAL_DEFINITION_PREFIX, UsageError, require_mapping

CREATE = "create"
UPDATE = "update"
DELETE = "delete"
UPSERT_OPERATIONS = (CREATE, UPDATE)
FRAGMENT_OPERATIONS = (*UPSERT_OPERATIONS, DELETE)

CODE_FIELDS = ("html", "css", "script", "json_schema")
FRAGMENT_FIELDS = {"id", "title", "function", "imports", *CODE_FIELDS}
LIMIT_FIELDS = (
    "pages",
    "sections_per_page",
    "modules_per_section",
    "section_templates",
    "section_template_fragments",
    "section_html_bytes",
    "section_script_bytes",
    "section_css_bytes",
    "request_json_bytes",
)


def ids(value: object, label: str = "ids", *, nonempty: bool = False) -> list[str]:
    if not isinstance(value, list) or (nonempty and not value):
        raise UsageError(f"{label} must be {'a non-empty' if nonempty else 'an'} array of UUIDs.")
    result = []
    for item in value:
        try:
            identifier = str(uuid.UUID(item)) if isinstance(item, str) else None
        except ValueError:
            identifier = None
        if identifier is None:
            raise UsageError(f"{label} must contain UUIDs.")
        if identifier not in result:
            result.append(identifier)
    return result


def decode_schema(raw: object, label: str) -> dict[str, object]:
    if not isinstance(raw, str):
        raise UsageError(f"{label}.json_schema must be a string.")
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        raise UsageError(f"{label}.json_schema must contain valid JSON.") from None
    return require_mapping(value, f"{label}.json_schema")


def fragment(value: object, *, request: bool = False, source_cas: bool = False) -> dict[str, object]:
    value = require_mapping(value, "Fragment")
    if request and value.keys() - (FRAGMENT_FIELDS | ({"base_updated_at"} if source_cas else set())):
        raise UsageError("Fragment request has unsupported fields.")
    for key in FRAGMENT_FIELDS - {"imports"}:
        if not isinstance(value.get(key), str):
            raise UsageError(f"Fragment.{key} must be a string.")
    identifier = ids([value["id"]], "Fragment.id")[0]
    imports = ids(value.get("imports"), "Fragment.imports")
    if request:
        if "base_updated_at" in value and (
            not isinstance(value["base_updated_at"], str) or not value["base_updated_at"]
        ):
            raise UsageError("Fragment.base_updated_at must be a non-empty source timestamp.")
        if not value["function"].strip():
            raise UsageError("Fragment.function must not be empty.")
        decode_schema(value["json_schema"], "Fragment")
    return {**value, "id": identifier, "imports": imports}


def fragments(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        raise UsageError("Fragments must be an array.")
    result = [fragment(item) for item in value]
    if len({item["id"] for item in result}) != len(result):
        raise UsageError("Fragments must have unique ids.")
    return result


def validate_diff(value: object) -> dict[str, object]:
    diff = require_mapping(value, "fragments_diff")
    if diff.keys() - set(FRAGMENT_OPERATIONS):
        raise UsageError("fragments_diff has unsupported fields.")
    normalized = {}
    touched = set()
    for operation in FRAGMENT_OPERATIONS:
        items = diff.get(operation, [])
        if operation == DELETE:
            items = ids(items, "fragments_diff.delete")
            keys = items
        else:
            if not isinstance(items, list):
                raise UsageError(f"fragments_diff.{operation} must be an array.")
            items = [fragment(item, request=True, source_cas=operation == UPDATE) for item in items]
            keys = [item["id"] for item in items]
        if len(set(keys)) != len(keys) or touched.intersection(keys):
            raise UsageError("A fragment id may appear only once in fragments_diff.")
        touched.update(keys)
        if operation in diff:
            normalized[operation] = items
    return normalized


def resulting_fragments(request: dict[str, object], existing: list[dict[str, object]]) -> list[dict[str, object]]:
    by_id = {item["id"]: item for item in fragments(existing)}
    diff = validate_diff(request.get("fragments_diff", {}))
    for identifier in diff.get(DELETE, []):
        by_id.pop(identifier, None)
    for operation in UPSERT_OPERATIONS:
        for item in diff.get(operation, []):
            if operation == CREATE and item["id"] in by_id:
                raise UsageError(f"Fragment {item['id']} already exists; use fragments_diff.update.")
            if operation == UPDATE and item["id"] not in by_id:
                raise UsageError(f"Pull fragment {item['id']} before updating it.")
            by_id[item["id"]] = item
    return list(by_id.values())


def reachable_fragments(roots: list[str], existing: list[dict[str, object]]) -> list[dict[str, object]]:
    """Select direct bindings and transitive imports without parsing unrelated code."""
    roots = ids(roots, "used_fragments")
    if not roots:
        return []
    by_id = {ids([item.get("id")], "Fragment.id")[0]: item for item in existing}
    selected = {}
    visiting = set()

    def visit(identifier: str) -> None:
        if identifier in visiting:
            raise UsageError(f"Fragment import cycle at {identifier}.")
        if identifier in selected:
            return
        if identifier not in by_id:
            raise UsageError(f"Missing fragment {identifier} in the local dependency catalog.")
        item = {
            **by_id[identifier],
            "id": identifier,
            "imports": ids(by_id[identifier].get("imports"), "Fragment.imports"),
        }
        visiting.add(identifier)
        for dependency in item["imports"]:
            visit(dependency)
        visiting.remove(identifier)
        selected[identifier] = item

    for identifier in roots:
        visit(identifier)
    return list(selected.values())


def combined_schema(
    raw: object,
    fragment_list: list[dict[str, object]],
    bff: dict[str, object] | None = None,
) -> tuple[dict[str, object], dict[str, object]]:
    """Resolve fragment schemas with document-local definitions kept in their own scope."""
    definitions = dict(require_mapping((bff or {}).get("definitions", {}), "Schema definitions"))

    def scoped(document: dict[str, object], prefix: str) -> dict[str, object]:
        own = require_mapping(document.get("definitions", {}), "Schema.definitions")

        def rewrite(node: object) -> object:
            if isinstance(node, dict):
                result = {}
                for key, value in node.items():
                    if key == "$ref" and isinstance(value, str) and value.startswith(DEFINITION_REF_PREFIX):
                        name = value[len(DEFINITION_REF_PREFIX) :]
                        if name in own:
                            value = f"{DEFINITION_REF_PREFIX}{prefix}{name}"
                    result[key] = rewrite(value)
                return result
            if isinstance(node, list):
                return [rewrite(item) for item in node]
            return node

        for name, node in own.items():
            definitions[prefix + name] = rewrite(node)
        return rewrite({key: value for key, value in document.items() if key != "definitions"})

    functions = set()
    for item in fragment_list:
        function = item.get("function")
        if not isinstance(function, str) or not function.strip() or function in functions:
            raise UsageError("Fragment function names must be unique non-empty strings.")
        functions.add(function)
        document = scoped(decode_schema(item["json_schema"], f"Fragment {item['id']}"), f"fragment:{item['id']}:")
        definitions[f"{PARTIAL_DEFINITION_PREFIX}{item['function']}"] = document
    document = scoped(decode_schema(raw, "Template"), "template:")
    return document, definitions


def check_schema(document: object, definitions: dict[str, object]) -> None:
    """Check every reachable field, including optional fields without an instance value."""
    seen = set()

    def walk(node: object) -> None:
        if not isinstance(node, (dict, bool)):
            raise UsageError("Schema nodes must be objects or booleans.")
        if isinstance(node, bool):
            return
        reference = node.get("$ref")
        if reference is not None:
            if not isinstance(reference, str):
                raise UsageError("Schema.$ref must be a string.")
            if reference in seen:
                return
            seen.add(reference)
            resolved, _ = schema_engine.resolve_node(node, definitions)
            walk(resolved)
        unsupported = set(node).intersection(schema_engine.UNSUPPORTED_CONSTRAINT_KEYWORDS)
        if unsupported:
            raise UsageError(f"Unsupported schema constraints: {', '.join(sorted(unsupported))}.")
        if "type" in node:
            types = node["type"] if isinstance(node["type"], list) else [node["type"]]
            if not types or any(not isinstance(kind, str) or kind not in schema_engine._TYPE_CHECKS for kind in types):
                raise UsageError("Schema.type contains an unsupported type.")
        schema_engine.check_constraint_shapes(node)
        if "required" in node and (
            not isinstance(node["required"], list) or any(not isinstance(key, str) for key in node["required"])
        ):
            raise UsageError("Schema.required must be an array of property names.")
        if "properties" in node:
            for child in require_mapping(node["properties"], "Schema.properties").values():
                walk(child)
        for key in ("items", "additionalProperties", "not"):
            if key in node:
                walk(node[key])
        if "anyOf" in node:
            if not isinstance(node["anyOf"], list) or not node["anyOf"]:
                raise UsageError("Schema.anyOf must be a non-empty array.")
            for child in node["anyOf"]:
                walk(child)

    walk(document)


def check_schemas(
    document: dict[str, object],
    fragment_list: list[dict[str, object]],
    definitions: dict[str, object],
) -> None:
    """Validate complete schemas, including unused optional fields and bound partials."""
    check_schema(document, definitions)
    for item in fragment_list:
        check_schema(definitions[f"{PARTIAL_DEFINITION_PREFIX}{item['function']}"], definitions)


def validate_dependencies(request: dict[str, object], existing: list[dict[str, object]], bff=None) -> None:
    available = resulting_fragments(request, existing)
    roots = ids(request.get("used_fragments", []), "used_fragments")
    selected = reachable_fragments(roots, available)
    document, definitions = combined_schema(request["json_schema"], selected, bff)
    check_schemas(document, selected, definitions)
    # Each upsert owns its imports; an unbound fragment cannot resolve a template ref.
    diff = validate_diff(request.get("fragments_diff", {}))
    for operation in UPSERT_OPERATIONS:
        for item in diff.get(operation, []):
            selected = reachable_fragments([item["id"]], available)
            document, definitions = combined_schema("{}", selected, bff)
            check_schemas(document, selected, definitions)


def limits(value: object) -> dict[str, object]:
    value = require_mapping(value, "Constructor limits")
    for key in LIMIT_FIELDS:
        if type(value.get(key)) is not int or value[key] < 0:
            raise UsageError(f"Constructor limits.{key} must be a non-negative integer.")
    return value


def check_size(body: dict[str, object], current_limits: dict[str, object], *, create: bool = False) -> None:
    wire = json.dumps(body, ensure_ascii=False).encode("utf-8")
    if len(wire) > current_limits["request_json_bytes"]:
        raise UsageError("Request exceeds the store's request_json_bytes limit.")
    new_code = ([body] if create else []) + body.get("fragments_diff", {}).get(CREATE, [])
    for item in new_code:
        for field in ("html", "css", "script"):
            if len(item.get(field, "").encode("utf-8")) > current_limits[f"section_{field}_bytes"]:
                raise UsageError(f"New {field} exceeds the store's section_{field}_bytes limit.")
