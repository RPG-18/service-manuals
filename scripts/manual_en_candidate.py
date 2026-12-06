"""Coordinator-only validation of source-verified EN derivatives.

Worker envelopes are never native documents or admission reports. Publication of
these immutable records still requires an independent full-page recheck.
"""
from __future__ import annotations

import copy
from collections import defaultdict, deque
import hashlib
import json
import math
import os
from itertools import zip_longest
import re
from pathlib import Path

from scripts.docling_manual import _relative_file, _unique_object, read_json, sha256, validate_document
from scripts.manual_en_materials import image_index
from scripts.manual_images import _write_new
from scripts.manual_pipeline_io import sync_directory

_BLOCKER_IDENTITY_KEYS = (
    "label", "parent", "prov", "ref", "bbox", "page_no", "charspan",
    "start_row_offset_idx", "end_row_offset_idx",
    "start_col_offset_idx", "end_col_offset_idx", "row_span", "col_span",
)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _same(left, right):
    return _json(left) == _json(right)


def _strict(value):
    if value is None or type(value) in (str, bool, int):
        return
    if type(value) is float and math.isfinite(value):
        return
    if type(value) is list:
        for child in value:
            _strict(child)
        return
    if type(value) is dict and all(type(key) is str for key in value):
        for child in value.values():
            _strict(child)
        return
    raise ValueError("Invalid JSON value")


def _keys(value, keys, label):
    if type(value) is not dict or set(value) != set(keys.split()):
        raise ValueError(f"Invalid {label} keys")


def _text(value, label):
    if type(value) is not str or not value.strip():
        raise ValueError(f"Expected nonempty {label}")


def _path(run, value):
    if isinstance(value, Path):
        value = value.relative_to(run).as_posix() if value.is_absolute() else value.as_posix()
    if type(value) is not str or any(part in ("", ".", "..") for part in value.split("/")):
        raise ValueError("Expected canonical RUN-relative path")
    return _relative_file(run, value)


def _pointer(value):
    if type(value) is not str or not value.startswith("/") or re.search(r"~(?![01])", value):
        raise ValueError("Expected non-root RFC6901 pointer")
    return [part.replace("~1", "/").replace("~0", "~") for part in value[1:].split("/")]


def _get(root, pointer):
    for key in _pointer(pointer):
        if isinstance(root, list):
            if not re.fullmatch(r"0|[1-9][0-9]*", key):
                raise ValueError("Invalid array pointer")
            root = root[int(key)]
        else:
            root = root[key]
    return root


def _within(child, parent):
    return child == parent or child.startswith(parent + "/")


def _walk(value, pointer=""):
    yield pointer, value
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _walk(child, pointer + "/" + key.replace("~", "~0").replace("/", "~1"))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, pointer + "/" + str(index))


def _changed_targets(before, after, pointer):
    """Expand journal containers so one field finding cannot authorize siblings."""
    if _same(before, after):
        return
    if type(before) is dict and type(after) is dict:
        for key in before.keys() | after.keys():
            child = pointer + "/" + key.replace("~", "~0").replace("/", "~1")
            if key not in before or key not in after:
                yield child
            else:
                yield from _changed_targets(before[key], after[key], child)
    elif type(before) is list and type(after) is list:
        for index in range(max(len(before), len(after))):
            child = pointer + "/" + str(index)
            if index >= len(before) or index >= len(after):
                yield child
            else:
                yield from _changed_targets(before[index], after[index], child)
    else:
        yield pointer


def _blocker_identity(value):
    """Compare source placement/references, not mutable sibling content."""
    if isinstance(value, dict):
        return {key: value[key] for key in _BLOCKER_IDENTITY_KEYS if key in value}
    if isinstance(value, list):
        return [_blocker_identity(child) for child in value]
    return value


def _preserve_blockers(before, after, findings):
    for finding in findings:
        target = finding["target"]
        if finding["category"] not in ("source_error", "unreadable") or target["kind"] == "region":
            continue
        pointer = target["pointer"].removeprefix("#")
        try:
            if not _same(_get(before, pointer), _get(after, pointer)):
                raise ValueError("Actual changed target overlaps source_error/unreadable finding")
            old, new = before, after
            for part in _pointer(pointer):
                if isinstance(old, list):
                    index = int(part)
                    identity = _blocker_identity(old[index])
                    if not isinstance(new, list) or index >= len(new) or not _same(
                            identity, _blocker_identity(new[index])):
                        raise ValueError("Moved source_error/unreadable identity")
                    # Indistinguishable owners cannot be safely associated after
                    # an array edit. Never relocate the report's original pointer.
                    if sum(_same(identity, _blocker_identity(item)) for item in old) > 1 and not _same(old, new):
                        raise ValueError("Ambiguous source_error/unreadable identity")
                    old, new = old[index], new[index]
                else:
                    old, new = old[part], new[part]
        except (KeyError, IndexError, TypeError):
            raise ValueError("Removed source_error/unreadable target") from None


def _image_shape(value, *, include_images=True):
    """Match retained array objects independently of self-ref renumbering."""
    if isinstance(value, dict):
        if not include_images and {"uri", "mimetype", "size"} <= value.keys():
            return "<ImageRef>"
        return {key: _image_shape(child, include_images=include_images)
                for key, child in value.items()
                if key != "self_ref" and (include_images or key != "image")}
    if isinstance(value, list):
        return [_image_shape(child, include_images=include_images) for child in value]
    return value


def _array_pairs(before, after):
    # Prefer exact surviving objects, including images, so deleting the first
    # of otherwise identical pictures does not compare its image to the next.
    # Then pair replacements by their non-image structure. In particular a
    # changed image cannot masquerade as an unrelated deletion plus insertion.
    pairs, used = {}, set()
    for include_images in (True, False):
        available = defaultdict(deque)
        for index, value in enumerate(after):
            if index not in used:
                available[_json(_image_shape(value, include_images=include_images))].append(index)
        for index, value in enumerate(before):
            if index not in pairs:
                matches = available[_json(_image_shape(value, include_images=include_images))]
                if matches:
                    pairs[index] = matches.popleft()
                    used.add(pairs[index])
    remaining_old = [index for index in range(len(before)) if index not in pairs]
    remaining_new = [index for index in range(len(after)) if index not in used]
    yield from pairs.items()
    yield from zip_longest(remaining_old, remaining_new)


def _image_pairs(before, after, old_pointer="", new_pointer=""):
    """Align surviving occurrences; flag only actual array insertions/deletions.

    Replacement objects are paired, not treated as an image removal plus addition:
    otherwise a broad array journal could conceal an unrelated image mutation.
    Matched containers retain both paths even when an optional image is absent.
    """
    if isinstance(before, dict) and isinstance(after, dict):
        if {"uri", "mimetype", "size"} <= before.keys() and {"uri", "mimetype", "size"} <= after.keys():
            yield old_pointer, new_pointer, False
            return
        for key in before.keys() | after.keys():
            suffix = "/" + key.replace("~", "~0").replace("/", "~1")
            yield from _image_pairs(before.get(key), after.get(key),
                                    old_pointer + suffix, new_pointer + suffix)
    elif isinstance(before, list) and isinstance(after, list):
        for left, right in _array_pairs(before, after):
            if left is not None and right is not None:
                yield from _image_pairs(before[left], after[right],
                                        old_pointer + "/" + str(left),
                                        new_pointer + "/" + str(right))
            elif left is not None:
                for suffix, node in _walk(before[left]):
                    if isinstance(node, dict) and {"uri", "mimetype", "size"} <= node.keys():
                        yield old_pointer + "/" + str(left) + suffix, None, True
            else:
                for suffix, node in _walk(after[right]):
                    if isinstance(node, dict) and {"uri", "mimetype", "size"} <= node.keys():
                        yield None, new_pointer + "/" + str(right) + suffix, True
    else:
        for value in (before, after):
            for suffix, node in _walk(value):
                if isinstance(node, dict) and {"uri", "mimetype", "size"} <= node.keys():
                    yield old_pointer + suffix, new_pointer + suffix, False


def _image_owner(before, after, old_pointer, new_pointer):
    """Return a baseline native owner only when its shifted identity is unique."""
    old, new = before, after
    owner = None
    traversed = ""
    for left, right in zip(_pointer(old_pointer), _pointer(new_pointer)):
        if isinstance(old, list):
            if not isinstance(new, list):
                return None
            a, b = int(left), int(right)
            shape = _image_shape(old[a], include_images=False)
            if not _same(shape, _image_shape(new[b], include_images=False)):
                return None
            if a != b or len(old) != len(new):
                if (sum(_same(shape, _image_shape(item, include_images=False)) for item in old) != 1
                        or sum(_same(shape, _image_shape(item, include_images=False)) for item in new) != 1):
                    return None
            old, new = old[a], new[b]
        elif isinstance(old, dict) and isinstance(new, dict):
            if left != right:
                return None
            old, new = old.get(left), new.get(right)
        else:
            break
        traversed += "/" + left.replace("~", "~0").replace("/", "~1")
        if isinstance(old, dict) and isinstance(new, dict) and "self_ref" in old and "self_ref" in new:
            owner = traversed
    return owner


def _fresh(run, view):
    # The canonical packet owner checks manifest, source and rule identities too.
    from scripts.manual_en import check_snapshot
    header = view["header"]
    check_snapshot(run, view["snapshot"],
                   context_pages=[int(page) for page in view["snapshot"]["entries"]
                                  if str(page) != str(header["page_no"])])
    for name in ("native", "raw", "corrections"):
        relative, expected = header[name + "_path"], header[name + "_sha256"]
        if relative is None:
            if expected is not None:
                raise ValueError(f"Invalid {name} binding")
        elif sha256(_path(run, relative)) != expected:
            raise ValueError(f"Stale {name} bytes")
    for entry in view["evidence"].values():
        if sha256(_path(run, entry["path"])) != entry["sha256"]:
            raise ValueError("Stale evidence bytes")
    for relative, expected in view["images"]["files"].items():
        if sha256(_path(run, relative)) != expected:
            raise ValueError("Stale image resource")


def _publish(path, data):
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"Conflicting immutable candidate output: {path.name}")
        return
    _write_new(path, data)
    with path.open("rb") as handle:
        os.fsync(handle.fileno())
    sync_directory(path.parent)


def validate_candidate(run, reply, view, *, job, attempt, candidate_path,
                       record_dir, preparer_worker_id, findings):
    """Validate the entire derivative and publish exact bytes in record_dir.

    ``candidate_path`` is the fixed worker output; returned ``candidate_path``
    names the coordinator's immutable copy. No production files are written.
    """
    run = Path(run).resolve()
    if isinstance(reply, (str, Path)):
        reply = read_json(_path(run, Path(reply)))
    _strict(reply)
    _keys(reply, "kind schema_version job attempt packet_id revision_id page_no candidate_path changes", "candidate envelope")
    header = view["header"]
    expected = {"kind": "native-en-candidate", "schema_version": 1, "job": job,
                "attempt": attempt, "packet_id": header["packet_id"],
                "revision_id": header["revision_id"], "page_no": header["page_no"]}
    for key, value in expected.items():
        if type(reply[key]) is not type(value) or reply[key] != value:
            raise ValueError(f"Candidate {key} mismatch")
    if header["stage"] != "en_prepare":
        raise ValueError("Candidate requires en_prepare packet")
    _text(preparer_worker_id, "preparer_worker_id")
    worker_path = _path(run, candidate_path)
    if reply["candidate_path"] != worker_path.relative_to(run).as_posix():
        raise ValueError("Candidate path mismatch")
    directory = _path(run, record_dir)
    baseline_path = _path(run, header["native_path"])
    logical = _path(run, header["logical_document_path"])
    if worker_path == baseline_path or worker_path == logical or directory == logical.parent:
        raise ValueError("Candidate outputs must be isolated from production and baseline")
    _fresh(run, view)
    baseline = read_json(baseline_path)
    candidate_bytes = worker_path.read_bytes()
    candidate = json.loads(candidate_bytes, object_pairs_hook=_unique_object)
    _strict(candidate)
    if _same(candidate, baseline):
        raise ValueError("No-op candidate")
    before_nodes = dict(_walk(baseline))
    for pointer, node in _walk(candidate):
        if isinstance(node, dict) and "origin" in node and isinstance(node["origin"], dict) and "uri" in node["origin"]:
            old = before_nodes.get(pointer)
            if not isinstance(old, dict) or not isinstance(old.get("origin"), dict) or "uri" not in old["origin"]:
                raise ValueError("Serializer origin.uri addition is forbidden")
    changes = reply["changes"]
    if type(changes) is not list or not changes:
        raise ValueError("Missing candidate changes")
    by_id = {}
    for finding in findings:
        if finding["id"] in by_id:
            raise ValueError("Duplicate finding ID")
        by_id[finding["id"]] = finding
    journaled = copy.deepcopy(baseline)
    pointers = []
    canonical_changes = []
    for change in changes:
        _keys(change, "target before after basis source_region evidence_ids explanation finding_ids", "change")
        _keys(change["target"], "kind pointer", "change target")
        kind, pointer = change["target"]["kind"], change["target"]["pointer"]
        if kind not in ("field", "object"):
            raise ValueError("Invalid change target kind")
        if kind == "object" and pointer.startswith("#/"):
            if pointer not in view["objects"]:
                raise ValueError("Unknown object self_ref")
            pointer = pointer[1:]
        _pointer(pointer)
        if kind == "field" and pointer not in view["inventory"]:
            raise ValueError("Unknown field target")
        if kind == "object" and not isinstance(_get(baseline, pointer), (dict, list)):
            raise ValueError("Object target is not structural")
        if any(_within(pointer, old) or _within(old, pointer) for old in pointers):
            raise ValueError("Overlapping or repeated change targets")
        pointers.append(pointer)
        if change["basis"] != "source_verified" or change["source_region"] not in view["scope"]["source_to_native"]:
            raise ValueError("Change requires source-verified region")
        _text(change["explanation"], "change explanation")
        for key in ("finding_ids", "evidence_ids"):
            ids = change[key]
            if type(ids) is not list or not ids or any(type(i) is not str for i in ids) or len(set(ids)) != len(ids):
                raise ValueError(f"Invalid {key}")
        if any(i not in view["evidence"] for i in change["evidence_ids"]):
            raise ValueError("Unknown change evidence")
        authorized = []
        for identity in change["finding_ids"]:
            finding = by_id.get(identity)
            if (finding is None or finding["category"] != "extraction_error" or finding["status"] != "open"
                    or not finding["recheck"] or not finding["evidence_ids"]
                    or not set(finding["evidence_ids"]) <= set(change["evidence_ids"])):
                raise ValueError("Change is not authorized by confirmed extraction finding")
            target = finding["target"]
            related = target["pointer"].removeprefix("#")
            if target["kind"] == "region":
                if related != change["source_region"]:
                    raise ValueError("Finding source region mismatch")
            elif not (_within(pointer, related) or _within(related, pointer)):
                raise ValueError("Finding target mismatch")
            authorized.append(target)
        if (not _same(_get(baseline, pointer), change["before"])
                or not _same(_get(candidate, pointer), change["after"])
                or _same(change["before"], change["after"])):
            raise ValueError("Change before/after mismatch or no-op")
        for changed in _changed_targets(change["before"], change["after"], pointer):
            if not any(target["kind"] == "region"
                       or _within(changed, target["pointer"].removeprefix("#"))
                       for target in authorized):
                raise ValueError("Actual changed target is not authorized by confirmed extraction finding")
            for finding in findings:
                target = finding["target"]
                if finding["category"] not in ("source_error", "unreadable"):
                    continue
                blocked = target["pointer"].removeprefix("#")
                if ((target["kind"] == "region" and blocked == change["source_region"])
                        or (target["kind"] != "region"
                            and (_within(changed, blocked) or _within(blocked, changed)))):
                    raise ValueError("Actual changed target overlaps source_error/unreadable finding")
        parts = _pointer(pointer)
        parent = journaled
        for part in parts[:-1]:
            parent = parent[int(part)] if isinstance(parent, list) else parent[part]
        parent[int(parts[-1]) if isinstance(parent, list) else parts[-1]] = copy.deepcopy(change["after"])
        canonical_changes.append({**change, "target": {"kind": kind, "pointer": pointer}})
    if not _same(journaled, candidate):
        raise ValueError("Unjournaled baseline-to-candidate diff")
    _preserve_blockers(baseline, candidate, findings)
    validation = validate_document(worker_path, header["page_no"], run, image_base=logical)
    if (set(validation) != {"errors", "findings"} or any(type(validation[k]) is not list for k in validation)
            or validation["errors"] or validation["findings"]):
        raise ValueError(f"Candidate native validation failed: {validation}")
    images = image_index(run, candidate, logical, output_dir=directory / "images")
    if any(not item["integrity_verified"] or not item["portable"] for item in images["occurrences"]):
        raise ValueError("Candidate has invalid/nonportable images")
    old_images = {item["pointer"]: item for item in view["images"]["occurrences"]}
    new_images = {item["pointer"]: item for item in images["occurrences"]}
    for old_pointer, new_pointer, structural in _image_pairs(baseline, candidate):
        old, new = old_images.get(old_pointer), new_images.get(new_pointer)
        if old is not None and new is not None and old["sha256"] == new["sha256"]:
            continue
        pointers = [pointer for pointer in (old_pointer, new_pointer) if pointer is not None]
        # Exact-image journals remain valid. Enclosing journals must explicitly
        # select the retained native owner's extraction finding, not just a
        # region/array finding authorizing a separate insertion or removal.
        owner = None if structural else _image_owner(baseline, candidate, old_pointer, new_pointer)
        if not any(
                change["target"]["pointer"] in (pointer, pointer + "/uri")
                or (structural and _within(pointer, change["target"]["pointer"]))
                or (owner is not None
                    and _within(owner, change["target"]["pointer"])
                    and any(by_id[identity]["target"]["kind"] == "object"
                            and by_id[identity]["target"]["pointer"].removeprefix("#") == owner
                            for identity in change["finding_ids"]))
                for change in canonical_changes for pointer in pointers):
            raise ValueError("Image bytes changed without specific source-verified image change")
    digest = hashlib.sha256(candidate_bytes).hexdigest()
    old_corrections = b"" if header["corrections_path"] is None else _path(run, header["corrections_path"]).read_bytes()
    audit = {"source_sha256": header["source_sha256"], "raw_sha256": header["raw_sha256"],
             "baseline_sha256": header["native_sha256"], "candidate_sha256": digest,
             "previous_corrections_sha256": header["corrections_sha256"],
             "recheck_report_path": (directory / "recheck-report.json").relative_to(run).as_posix(),
             "changes": canonical_changes}
    corrections = old_corrections + b"\n\n## Source-verified EN candidate (pending independent recheck)\n\n```json\n" + _json(audit).encode() + b"\n```\n"
    canonical_path = directory / "candidate.json"
    if canonical_path == worker_path:
        raise ValueError("Coordinator candidate copy must be separate from worker output")
    corrections_path = directory / "corrections.md"
    record = {"kind": "native-en-candidate-record", "schema_version": 1,
              "page_no": header["page_no"], "job": job, "attempt": attempt,
              "packet_id": header["packet_id"], "revision_id": header["revision_id"],
              "candidate_path": canonical_path.relative_to(run).as_posix(), "candidate_sha256": digest,
              "baseline_path": header["native_path"], "baseline_sha256": header["native_sha256"],
              "corrections_path": corrections_path.relative_to(run).as_posix(),
              "corrections_sha256": hashlib.sha256(corrections).hexdigest(),
              "preparer_worker_id": preparer_worker_id, "changes": canonical_changes,
              "findings": findings, "evidence": view["evidence"], "validation": validation,
              "images": images, "snapshot": view["snapshot"], "audit": audit}
    # Recheck dependencies once more before publishing any coordinator authority.
    _fresh(run, view)
    if worker_path.read_bytes() != candidate_bytes:
        raise ValueError("Candidate bytes changed during validation")
    for relative, expected_hash in images["files"].items():
        if sha256(_path(run, relative)) != expected_hash:
            raise ValueError("Stale candidate image resource")
    outputs = ((canonical_path, candidate_bytes), (corrections_path, corrections),
               (directory / "candidate-record.json", (_json(record) + "\n").encode()))
    for path, data in outputs:
        if path.exists() and path.read_bytes() != data:
            raise ValueError(f"Conflicting immutable candidate output: {path.name}")
    for path, data in outputs:
        _publish(path, data)
    return record
