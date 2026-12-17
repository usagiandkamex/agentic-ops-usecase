"""Read-only, scope-limited Azure Firewall configuration audit."""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
from http.client import HTTPException, IncompleteRead
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


VERSION = 1
API_VERSION = "2026-03-01"
HOST = "management.azure.com"
AZURE_ATTEMPTS = 3
RETRYABLE_ARM_STATUS = {408, 429, 500, 502, 503, 504}
MAX_RETRY_AFTER = 60
REPO = Path(__file__).resolve().parents[3]
DEFAULT_STORE = REPO / "usecases" / "006-azure-config-change-audit" / "reports" / "audit"
KINDS = {"firewall", "policy", "group", "collection", "rule"}
RULE_TYPES = {"NetworkRule", "ApplicationRule", "NatRule"}
STRING_LISTS = {
    "sourceAddresses", "sourceIpGroups", "destinationAddresses", "destinationIpGroups",
    "destinationFqdns", "destinationPorts", "ipProtocols", "targetFqdns", "fqdnTags",
    "webCategories", "sourceGeoLocations", "destinationGeoLocations", "sourceKubeSelectorGroups",
    "targetUrls",
}
RULE_FIELDS = STRING_LISTS | {
    "protocols", "translatedAddress", "translatedFqdn", "translatedPort",
    "terminateTLS", "ruleType",
}
RULE_TYPE_FIELDS = {
    "NetworkRule": {
        "ruleType", "sourceAddresses", "sourceIpGroups", "sourceGeoLocations", "sourceKubeSelectorGroups",
        "destinationAddresses", "destinationIpGroups", "destinationFqdns", "destinationGeoLocations",
        "destinationPorts", "ipProtocols",
    },
    "ApplicationRule": {
        "ruleType", "sourceAddresses", "sourceIpGroups", "sourceKubeSelectorGroups", "destinationAddresses",
        "targetFqdns", "targetUrls", "fqdnTags", "webCategories", "protocols", "terminateTLS",
    },
    "NatRule": {
        "ruleType", "sourceAddresses", "sourceIpGroups", "destinationAddresses", "destinationPorts",
        "ipProtocols", "translatedAddress", "translatedFqdn", "translatedPort",
    },
}
RESOURCE_FIELDS = {
    "firewall": {"firewallPolicy"},
    "policy": {"threatIntelMode"},
    "group": {"priority"},
    "collection": {"priority", "action", "ruleCollectionType"},
    "rule": RULE_FIELDS,
}
FIELD_PATH = {
    "firewall": "properties",
    "policy": "properties",
    "group": "properties",
    "collection": "properties.ruleCollections[]",
    "rule": "properties.ruleCollections[].rules[]",
}
NESTED_PATH = {("firewall", "firewallPolicy"): "properties.firewallPolicy.id",
               ("collection", "action"): "properties.ruleCollections[].action.type"}


class AuditError(Exception):
    """A safe error code, never containing resource-derived content."""


def fail(code: str) -> None:
    raise AuditError(code)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def load_json(path: Path) -> object:
    if path.is_symlink() or not path.is_file():
        fail("invalid_record")
    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    except (OSError, ValueError, TypeError):
        fail("invalid_record")


def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            fail("duplicate_field")
        result[key] = value
    return result


def write_json(path: Path, value: object) -> None:
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def write_text(path: Path, value: str) -> None:
    if path.exists() or path.is_symlink():
        fail("record_exists")
    temp = path.with_name("." + path.name + "." + uuid.uuid4().hex)
    try:
        with temp.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(value)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def validate_scope(subscription: str, resource_group: str) -> tuple[str, str]:
    try:
        subscription = str(uuid.UUID(subscription))
    except (ValueError, AttributeError):
        fail("invalid_scope")
    if not isinstance(resource_group, str) or not re.fullmatch(r"[\w.()\-]{1,90}", resource_group, re.UNICODE):
        fail("invalid_scope")
    if resource_group.endswith("."):
        fail("invalid_scope")
    return subscription, resource_group


def verify_store(path: Path, external: bool) -> Path:
    root = path.expanduser().resolve()
    repo = REPO.resolve()
    if external:
        if root == repo or repo in root.parents or root in repo.parents:
            fail("external_store_inside_repository")
        if not root.is_dir():
            fail("external_store_missing")
        try:
            def common_dir(directory: Path) -> Path | None:
                proc = subprocess.run(
                    ["git", "-C", str(directory), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                    capture_output=True, text=True, check=False,
                )
                return Path(proc.stdout.strip()).resolve() if proc.returncode == 0 else None
            public_common = common_dir(repo)
            if public_common is None:
                fail("git_unavailable")
            if common_dir(root) == public_common:
                fail("external_store_inside_repository")
        except OSError:
            fail("git_unavailable")
    else:
        if root != DEFAULT_STORE.resolve() or repo not in root.parents:
            fail("invalid_default_store")
        rel = root.relative_to(repo).as_posix() + "/probe.json"
        try:
            ignored = subprocess.run(
                ["git", "-C", str(repo), "check-ignore", "-q", "--no-index", "--", rel],
                capture_output=True, check=False,
            )
            tracked = subprocess.run(
                ["git", "-C", str(repo), "ls-files", "-z", "--", root.relative_to(repo).as_posix()],
                capture_output=True, check=False,
            )
        except OSError:
            fail("git_unavailable")
        if ignored.returncode != 0 or tracked.returncode != 0 or tracked.stdout:
            fail("public_store_not_ignored")
        root.mkdir(parents=True, exist_ok=True)
    return root


def checked_child(parent: Path, name: str) -> Path:
    child = parent / name
    if child.is_symlink() or child.resolve().parent != parent.resolve():
        fail("invalid_store_path")
    return child


@contextlib.contextmanager
def locked_scope(scope_dir: Path):
    lock = checked_child(scope_dir, ".lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        fail("scope_locked")
    try:
        os.close(fd)
        yield scope_dir
    finally:
        lock.unlink()


def scope_hash_for(subscription: str, resource_group: str) -> str:
    return hashlib.sha256(
        (f"{VERSION}|{API_VERSION}|" + subscription + "|" + resource_group.casefold()).encode()
    ).hexdigest()


def scope_directory(root: Path, subscription: str, resource_group: str) -> Path:
    subscription_dir = checked_child(root, "sub-" + subscription)
    subscription_dir.mkdir(exist_ok=True)
    scope_dir = checked_child(subscription_dir, "rg-" + resource_group.casefold())
    scope_dir.mkdir(exist_ok=True)
    return scope_dir


def run_token(name: str) -> str:
    match = re.fullmatch(r"(?:\d{8}-\d{6}\d{6}Z-)?(run-[0-9a-f]{32})", name)
    if not match:
        fail("invalid_store_path")
    return match.group(1)


def timestamped_run(timestamp: str, ref: str) -> str:
    try:
        instant = dt.datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if instant.utcoffset() is None:
            fail("invalid_record")
    except (ValueError, AttributeError):
        fail("invalid_record")
    return instant.astimezone(dt.timezone.utc).strftime("%Y%m%d-%H%M%S%fZ-") + ref


def legacy_runs(root: Path, scope_hash: str) -> list[Path]:
    legacy = checked_child(root, "scope-" + scope_hash)
    if not legacy.exists():
        return []
    if not legacy.is_dir():
        fail("invalid_store_path")
    runs = []
    for item in legacy.iterdir():
        if item.name == ".lock":
            fail("scope_locked")
        if item.is_symlink() or not item.is_dir() or not re.fullmatch(r"run-[0-9a-f]{32}", item.name):
            fail("invalid_store_path")
        runs.append(item)
    return runs


def migrate_legacy(root: Path, subscription: str, resource_group: str) -> int:
    subscription, resource_group = validate_scope(subscription, resource_group)
    scope_hash = scope_hash_for(subscription, resource_group)
    scope_dir = scope_directory(root, subscription, resource_group)
    with locked_scope(scope_dir):
        runs = legacy_runs(root, scope_hash)
        if runs:
            baseline_for(runs[0].parent, scope_hash)
        planned = []
        for run in runs:
            snapshot_path = run / "snapshot.json"
            if snapshot_path.exists():
                timestamp = validate_snapshot(load_json(snapshot_path), scope_hash)["startedAt"]
            else:
                timestamp = dt.datetime.fromtimestamp(run.stat().st_mtime, dt.timezone.utc).isoformat()
            target = checked_child(scope_dir, timestamped_run(timestamp, run.name))
            if target.exists() or target.is_symlink():
                fail("record_exists")
            planned.append((run, target))
        for source, target in planned:
            source.rename(target)
        return len(planned)


def list_url(subscription: str, resource_group: str, kind: str, policy: str | None = None) -> str:
    base = f"https://{HOST}/subscriptions/{subscription}/resourceGroups/{quote(resource_group, safe='')}"
    base += "/providers/Microsoft.Network/"
    if kind == "firewall":
        base += "azureFirewalls"
    elif kind == "policy":
        base += "firewallPolicies"
    elif kind == "group" and policy is not None:
        base += f"firewallPolicies/{quote(policy, safe='')}/ruleCollectionGroups"
    else:
        fail("invalid_request")
    return f"{base}?api-version={API_VERSION}"


def validate_page_url(url: str, initial: str) -> None:
    try:
        actual = urlsplit(url)
        expected = urlsplit(initial)
        query = parse_qs(actual.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        fail("invalid_next_link")
    if (
        actual.scheme != "https" or actual.netloc.lower() != HOST
        or actual.path.lower() != expected.path.lower() or actual.fragment
        or query.get("api-version") != [API_VERSION]
    ):
        fail("invalid_next_link")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def azure_token(az: str, subscription: str) -> str | None:
    try:
        result = subprocess.run(
            [az, "account", "get-access-token", "--subscription", subscription,
             "--resource", "https://management.azure.com/", "--query", "accessToken",
             "--output", "tsv", "--only-show-errors"],
            capture_output=True, text=True, encoding="utf-8", timeout=120, check=False,
        )
    except subprocess.TimeoutExpired:
        return None
    except (OSError, UnicodeError, subprocess.SubprocessError):
        fail("azure_auth_failed")
    if result.returncode:
        return None
    token = result.stdout.strip()
    if not token or "\n" in token or "\r" in token:
        fail("azure_auth_failed")
    return token


def arm_get(url: str, subscription: str) -> object:
    az = shutil.which("az")
    if az is None:
        fail("azure_cli_unavailable")
    token = None
    for attempt in range(1, AZURE_ATTEMPTS + 1):
        if token is None:
            token = azure_token(az, subscription)
            if token is None:
                if attempt == AZURE_ATTEMPTS:
                    fail("azure_auth_retries_exhausted")
                time.sleep(attempt)
                continue
        delay = attempt
        try:
            request = Request(url, method="GET", headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
            with build_opener(NoRedirect()).open(request, timeout=120) as response:
                body = response.read()
        except HTTPError as exc:
            exc.close()
            if exc.code not in RETRYABLE_ARM_STATUS:
                fail("arm_request_failed")
            retry_after = exc.headers.get("Retry-After", "").strip() if exc.headers else ""
            if attempt < AZURE_ATTEMPTS and re.fullmatch(r"[0-9]+", retry_after):
                seconds = retry_after.lstrip("0") or "0"
                if len(seconds) > len(str(MAX_RETRY_AFTER)) or int(seconds) > MAX_RETRY_AFTER:
                    fail("arm_retry_wait_exceeded")
                delay = max(delay, int(seconds))
        except (URLError, TimeoutError, ConnectionError, IncompleteRead):
            pass
        except HTTPException:
            raise AuditError("arm_request_failed") from None
        except (OSError, ValueError):
            fail("arm_request_failed")
        else:
            try:
                return json.loads(body, object_pairs_hook=unique_object)
            except (ValueError, TypeError):
                fail("invalid_arm_response")
        if attempt < AZURE_ATTEMPTS:
            time.sleep(delay)
    fail("arm_request_retries_exhausted")


def list_all(url: str, subscription: str, fetch=arm_get) -> list[dict]:
    seen: set[str] = set()
    records: list[dict] = []
    current = url
    while True:
        validate_page_url(current, url)
        if current in seen or len(seen) >= 10000:
            fail("invalid_next_link")
        seen.add(current)
        page = fetch(current, subscription)
        if not isinstance(page, dict) or not isinstance(page.get("value"), list):
            fail("invalid_arm_response")
        if any(not isinstance(item, dict) for item in page["value"]):
            fail("invalid_arm_response")
        records.extend(page["value"])
        link = page.get("nextLink")
        if link is None:
            return records
        if not isinstance(link, str) or not link:
            fail("invalid_next_link")
        current = link


def object_value(value: object) -> dict:
    if not isinstance(value, dict):
        fail("invalid_arm_response")
    return value


def identity(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 1024:
        fail("invalid_arm_response")
    return value


def selected(kind: str, source: dict) -> dict:
    result: dict[str, object] = {}
    for key in sorted(RESOURCE_FIELDS[kind] & source.keys()):
        value = source[key]
        if key in STRING_LISTS:
            if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
                fail("invalid_arm_response")
            if len(set(value)) != len(value):
                fail("duplicate_value")
            value = sorted(value)
        elif key == "protocols":
            if not isinstance(value, list):
                fail("invalid_arm_response")
            parsed = []
            for entry in value:
                obj = object_value(entry)
                if set(obj) - {"protocolType", "port"} or not isinstance(obj.get("protocolType"), str):
                    fail("invalid_arm_response")
                if obj["protocolType"] not in {"Http", "Https"}:
                    fail("invalid_arm_response")
                if "port" in obj and (type(obj["port"]) is not int or not 0 <= obj["port"] <= 64000):
                    fail("invalid_arm_response")
                parsed.append(obj)
            if len({canonical(item) for item in parsed}) != len(parsed):
                fail("duplicate_value")
            value = sorted(parsed, key=canonical)
        elif key in {"firewallPolicy", "action"}:
            obj = object_value(value)
            subkey = "id" if key == "firewallPolicy" else "type"
            if not isinstance(obj.get(subkey), str):
                fail("invalid_arm_response")
            value = {subkey: obj[subkey]}
        elif key == "priority":
            if type(value) is not int:
                fail("invalid_arm_response")
        elif key == "terminateTLS":
            if type(value) is not bool:
                fail("invalid_arm_response")
        elif not isinstance(value, str):
            fail("invalid_arm_response")
        result[key] = value
    return result


def resource_id(item: dict, expected_base: str) -> tuple[str, str]:
    name = identity(item.get("name"))
    resource = identity(item.get("id"))
    if "/" in name or resource.rstrip("/").lower() != (expected_base + "/" + name).lower():
        fail("scope_mismatch")
    return name, resource.lower()


def collect(subscription: str, resource_group: str, fetch=arm_get) -> list[dict]:
    entities: list[dict] = []
    root = f"/subscriptions/{subscription}/resourcegroups/{resource_group}/providers/microsoft.network"
    for kind, segment in (("firewall", "azurefirewalls"), ("policy", "firewallpolicies")):
        url = list_url(subscription, resource_group, kind)
        for item in list_all(url, subscription, fetch):
            name, rid = resource_id(item, root + "/" + segment)
            props = object_value(item.get("properties"))
            if "provisioningState" in props and props["provisioningState"] != "Succeeded":
                fail("resource_not_ready")
            entities.append({"kind": kind, "identity": rid, "parent": None,
                             "displayName": name, "values": selected(kind, props)})
            if kind != "policy":
                continue
            for group in list_all(list_url(subscription, resource_group, "group", name), subscription, fetch):
                gname, gid = resource_id(group, rid + "/rulecollectiongroups")
                gp = object_value(group.get("properties"))
                if "provisioningState" in gp and gp["provisioningState"] != "Succeeded":
                    fail("resource_not_ready")
                collections = gp.get("ruleCollections")
                if not isinstance(collections, list):
                    fail("incomplete_collection")
                entities.append({"kind": "group", "identity": gid, "parent": rid,
                                 "displayName": gname, "values": selected("group", gp)})
                for collection in collections:
                    c = object_value(collection)
                    cname = identity(c.get("name"))
                    if "/" in cname:
                        fail("invalid_arm_response")
                    cid = gid + "/collection/" + cname.casefold()
                    rules = c.get("rules")
                    ctype = c.get("ruleCollectionType")
                    if ctype not in {"FirewallPolicyFilterRuleCollection", "FirewallPolicyNatRuleCollection"}:
                        fail("unsupported_collection_type")
                    if not isinstance(rules, list):
                        fail("incomplete_collection")
                    entities.append({"kind": "collection", "identity": cid, "parent": gid,
                                     "displayName": cname, "values": selected("collection", c)})
                    for rule in rules:
                        r = object_value(rule)
                        rname = identity(r.get("name"))
                        if "/" in rname:
                            fail("invalid_arm_response")
                        if r.get("ruleType") not in RULE_TYPES:
                            fail("unsupported_rule_type")
                        if set(r) & (RULE_FIELDS - RULE_TYPE_FIELDS[r["ruleType"]]):
                            fail("invalid_rule_fields")
                        if (r["ruleType"] == "NatRule") != (ctype == "FirewallPolicyNatRuleCollection"):
                            fail("invalid_rule_type")
                        entities.append({"kind": "rule", "identity": cid + "/rule/" + rname.casefold(),
                                         "parent": cid, "displayName": rname, "values": selected("rule", r)})
    keys = [(e["kind"], e["identity"]) for e in entities]
    if len(set(keys)) != len(keys):
        fail("duplicate_identity")
    return sorted(entities, key=lambda e: (e["kind"], e["identity"]))


def validate_entities(entities: object) -> list[dict]:
    if not isinstance(entities, list):
        fail("invalid_record")
    keys: set[tuple[str, str]] = set()
    identities: set[str] = set()
    for entity in entities:
        if not isinstance(entity, dict) or set(entity) not in (
            {"kind", "identity", "parent", "values"},
            {"kind", "identity", "parent", "values", "displayName"},
        ):
            fail("invalid_record")
        kind = entity["kind"]
        if not isinstance(kind, str) or kind not in KINDS or not isinstance(entity["identity"], str):
            fail("invalid_record")
        if entity["parent"] is not None and not isinstance(entity["parent"], str):
            fail("invalid_record")
        if "displayName" in entity and (
            not isinstance(entity["displayName"], str) or not entity["displayName"]
            or "/" in entity["displayName"]
            or entity["displayName"].casefold() != entity["identity"].rsplit("/", 1)[-1].casefold()
        ):
            fail("invalid_record")
        values = object_value(entity["values"])
        if set(values) - RESOURCE_FIELDS[kind] or selected(kind, values) != values:
            fail("invalid_record")
        if kind == "rule":
            rule_type = values.get("ruleType")
            if not isinstance(rule_type, str) or rule_type not in RULE_TYPES:
                fail("invalid_record")
            if set(values) - RULE_TYPE_FIELDS[rule_type]:
                fail("invalid_record")
        if kind == "collection" and values.get("ruleCollectionType") not in {
            "FirewallPolicyFilterRuleCollection", "FirewallPolicyNatRuleCollection"
        }:
            fail("invalid_record")
        key = (kind, entity["identity"])
        if entity["identity"] in identities:
            fail("duplicate_identity")
        keys.add(key)
        identities.add(entity["identity"])
    parents = {"group": "policy", "collection": "group", "rule": "collection"}
    by_key = {(e["kind"], e["identity"]): e for e in entities}
    for entity in entities:
        kind = entity["kind"]
        if kind in parents:
            if (parents[kind], entity["parent"]) not in keys:
                fail("invalid_record")
            if kind == "rule":
                collection = by_key[("collection", entity["parent"])]
                if (entity["values"]["ruleType"] == "NatRule") != (
                    collection["values"]["ruleCollectionType"] == "FirewallPolicyNatRuleCollection"
                ):
                    fail("invalid_record")
        elif entity["parent"] is not None:
            fail("invalid_record")
    return entities


def validate_snapshot(data: object, scope_hash: str) -> dict:
    if not isinstance(data, dict) or set(data) != {
        "version", "apiVersion", "scopeHash", "scopeAlias", "startedAt", "endedAt", "aliases", "entities"
    }:
        fail("invalid_record")
    if data["version"] != VERSION or data["apiVersion"] != API_VERSION or data["scopeHash"] != scope_hash:
        fail("incompatible_record")
    if not isinstance(data["scopeAlias"], str) or not re.fullmatch(r"scope-[0-9a-f]{16}", data["scopeAlias"]):
        fail("invalid_record")
    for field in ("startedAt", "endedAt"):
        try:
            if not isinstance(data[field], str) or not re.fullmatch(
                r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z", data[field]
            ):
                fail("invalid_record")
            dt.datetime.fromisoformat(data[field].replace("Z", "+00:00"))
        except ValueError:
            fail("invalid_record")
    if data["endedAt"] < data["startedAt"]:
        fail("invalid_record")
    aliases = data["aliases"]
    if not isinstance(aliases, dict):
        fail("invalid_record")
    seen: set[str] = set()
    for key, alias in aliases.items():
        if not isinstance(key, str) or not isinstance(alias, str):
            fail("invalid_record")
        if not re.fullmatch(r"(firewall|policy|group|collection|rule)-[0-9]{6}", alias) or alias in seen:
            fail("invalid_record")
        if not key.startswith(alias.split("-")[0] + "|"):
            fail("invalid_record")
        seen.add(alias)
    for entity in validate_entities(data["entities"]):
        if entity["kind"] + "|" + entity["identity"] not in aliases:
            fail("invalid_record")
    return data


def allocate_aliases(entities: list[dict], baseline: dict | None) -> tuple[str, dict[str, str]]:
    aliases = dict(baseline["aliases"]) if baseline else {}
    scope_alias = baseline["scopeAlias"] if baseline else "scope-" + uuid.uuid4().hex[:16]
    counters = {kind: 0 for kind in KINDS}
    for alias in aliases.values():
        kind, number = alias.split("-")
        counters[kind] = max(counters[kind], int(number))
    for entity in sorted(entities, key=lambda e: (e["kind"], e["identity"])):
        kind = entity["kind"]
        key = kind + "|" + entity["identity"]
        if key not in aliases:
            counters[kind] += 1
            if counters[kind] > 999999:
                fail("alias_limit")
            aliases[key] = f"{kind}-{counters[kind]:06d}"
    return scope_alias, aliases


def hierarchy(entity: dict, lookup: dict[str, dict], aliases: dict[str, str], scope_alias: str) -> str:
    parts = []
    current: dict | None = entity
    while current is not None:
        alias = aliases.get(current["kind"] + "|" + current["identity"])
        if alias is None:
            fail("invalid_record")
        parts.append(alias)
        current = lookup.get(current["parent"]) if current["parent"] is not None else None
    return "/".join([scope_alias] + list(reversed(parts)))


def compare(baseline: dict | None, current: dict, prior_ref: str | None, current_ref: str) -> dict:
    base = {
        "version": VERSION,
        "status": "no_baseline",
        "comparison": {"baseline": None, "current": current["endedAt"]},
        "changes": [],
    }
    if baseline is None:
        return base
    base["comparison"]["baseline"] = baseline["endedAt"]
    old = {(e["kind"], e["identity"]): e for e in baseline["entities"]}
    new = {(e["kind"], e["identity"]): e for e in current["entities"]}
    old_lookup = {e["identity"]: e for e in baseline["entities"]}
    new_lookup = {e["identity"]: e for e in current["entities"]}
    aliases = current["aliases"]
    rows = []
    for key in sorted(old.keys() | new.keys()):
        before, after = old.get(key), new.get(key)
        entity = after or before
        kind = entity["kind"]
        alias = hierarchy(entity, new_lookup if after else old_lookup, aliases, current["scopeAlias"])
        previous = before["values"] if before else {}
        latest = after["values"] if after else {}
        fields = sorted(previous.keys() | latest.keys())
        if not fields and (before is None or after is None):
            fields = [""]
        for field in fields:
            old_present = before is not None and (not field or field in previous)
            new_present = after is not None and (not field or field in latest)
            if old_present and new_present and previous[field] == latest[field]:
                continue
            change_type = "modified" if old_present and new_present else "added" if new_present else "removed"
            path = NESTED_PATH.get((kind, field), FIELD_PATH[kind] + ("." + field if field else ""))
            rows.append({
                "changeKey": "|".join((alias, kind, path, change_type)),
                "alias": alias, "resourceType": kind, "changeType": change_type, "armPath": path,
                "evidence": {"baseline": prior_ref if old_present else None, "current": current_ref if new_present else None},
            })
    rows.sort(key=lambda row: row["changeKey"])
    if len({row["changeKey"] for row in rows}) != len(rows):
        fail("duplicate_change_key")
    base["changes"] = rows
    base["status"] = "changes_detected" if rows else "no_changes"
    return base


def compatible_snapshot(data: object) -> bool:
    if not isinstance(data, dict) or type(data.get("version")) is not int or not isinstance(
        data.get("apiVersion"), str
    ):
        fail("invalid_record")
    return data["version"] == VERSION and data["apiVersion"] == API_VERSION


def baseline_for(scope_dir: Path, scope_hash: str) -> tuple[dict | None, str | None]:
    latest: tuple[str, dict, str] | None = None
    for run in scope_dir.iterdir():
        if run.name == ".lock":
            continue
        if run.is_symlink() or not run.is_dir():
            fail("invalid_store_path")
        ref = run_token(run.name)
        marker = run / "complete.json"
        if not marker.exists():
            continue
        snapshot_data = load_json(run / "snapshot.json")
        if not compatible_snapshot(snapshot_data):
            continue
        commit = load_json(marker)
        if not isinstance(commit, dict) or set(commit) != {"version", "resultStatus"}:
            fail("invalid_record")
        if commit["version"] != VERSION or commit["resultStatus"] not in {"no_baseline", "no_changes", "changes_detected"}:
            fail("invalid_record")
        snapshot = validate_snapshot(snapshot_data, scope_hash)
        result = load_json(run / "result.json")
        validate_result(result)
        if result["status"] != commit["resultStatus"] or result["comparison"]["current"] != snapshot["endedAt"]:
            fail("invalid_record")
        if latest is None or (snapshot["endedAt"], ref) > (latest[0], latest[2]):
            latest = (snapshot["endedAt"], snapshot, ref)
    if latest is None:
        return None, None
    _, snapshot, ref = latest
    return snapshot, ref


def validate_result(result: object) -> None:
    if not isinstance(result, dict) or set(result) != {"version", "status", "comparison", "changes"}:
        fail("invalid_record")
    if result["version"] != VERSION or result["status"] not in {"changes_detected", "no_changes", "no_baseline", "indeterminate"}:
        fail("invalid_record")
    comparison = result["comparison"]
    if not isinstance(comparison, dict) or set(comparison) != {"baseline", "current"}:
        fail("invalid_record")
    for field in ("baseline", "current"):
        value = comparison[field]
        if value is not None:
            try:
                if not isinstance(value, str) or dt.datetime.fromisoformat(value.replace("Z", "+00:00")).utcoffset() is None:
                    fail("invalid_record")
            except ValueError:
                fail("invalid_record")
    if result["status"] == "no_baseline" and comparison["baseline"] is not None:
        fail("invalid_record")
    if result["status"] in {"no_baseline", "no_changes", "changes_detected"} and comparison["current"] is None:
        fail("invalid_record")
    if result["status"] in {"no_changes", "changes_detected"} and (
        comparison["baseline"] is None or comparison["current"] is None
        or comparison["baseline"] > comparison["current"]
    ):
        fail("invalid_record")
    changes = result["changes"]
    if not isinstance(changes, list) or (result["status"] == "changes_detected") != bool(changes):
        fail("invalid_record")
    seen = set()
    for row in changes:
        if not isinstance(row, dict) or set(row) != {"changeKey", "alias", "resourceType", "changeType", "armPath", "evidence"}:
            fail("invalid_record")
        kind = row["resourceType"]
        if not isinstance(kind, str) or kind not in KINDS or row["changeType"] not in {"added", "removed", "modified"}:
            fail("invalid_record")
        if not isinstance(row["alias"], str) or not re.fullmatch(
            r"scope-[0-9a-f]{16}(?:/(?:firewall|policy|group|collection|rule)-[0-9]{6})+", row["alias"]
        ):
            fail("invalid_record")
        valid_paths = {FIELD_PATH[kind]} | {
            NESTED_PATH.get((kind, f), FIELD_PATH[kind] + "." + f) for f in RESOURCE_FIELDS[kind]
        }
        if row["armPath"] not in valid_paths:
            fail("invalid_record")
        key = "|".join((row["alias"], kind, row["armPath"], row["changeType"]))
        if row["changeKey"] != key or key in seen:
            fail("invalid_record")
        seen.add(key)
        evidence = row["evidence"]
        if not isinstance(evidence, dict) or set(evidence) != {"baseline", "current"}:
            fail("invalid_record")
        for ref in evidence.values():
            if ref is not None and (not isinstance(ref, str) or not re.fullmatch(r"run-[0-9a-f]{32}", ref)):
                fail("invalid_record")
        if (evidence["baseline"] is not None) != (row["changeType"] != "added"):
            fail("invalid_record")
        if (evidence["current"] is not None) != (row["changeType"] != "removed"):
            fail("invalid_record")


def markdown_text(value: object, *, table_cell: bool = False) -> str:
    text = value if isinstance(value, str) and value else json.dumps(value, ensure_ascii=False, sort_keys=True)
    if re.search(r"(?i)(password|secret|token|signature|sig|api[_-]?key)\s*[=:]|bearer\s+\S+|https?://\S+\?", text):
        return "機微情報の可能性があるため非表示（ローカル証跡を確認）"
    text = re.sub(r"[\x00-\x1f\x7f]", lambda match: json.dumps(match[0])[1:-1], text)
    if table_cell:
        # GFM tables consume the pipe escape even inside code spans.
        text = text.replace("|", r"\|")
    delimiter = "`" * (1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    if text.strip(" ") and (text.startswith(("`", " ")) or text.endswith(("`", " "))):
        text = f" {text} "
    return f"{delimiter}{text}{delimiter}"


def entity_name(entity: dict) -> str:
    if "displayName" in entity:
        return markdown_text(entity["displayName"])
    return markdown_text(entity["identity"].rsplit("/", 1)[-1]) + "（旧記録のため大文字・小文字は未確認）"


def render_draft(result: dict, baseline: dict, current: dict, prior_ref: str, current_ref: str) -> str:
    validate_result(result)
    if result["status"] != "changes_detected" or compare(baseline, current, prior_ref, current_ref) != result:
        fail("invalid_record")
    old = {(e["kind"], e["identity"]): e for e in baseline["entities"]}
    new = {(e["kind"], e["identity"]): e for e in current["entities"]}
    old_lookup = {e["identity"]: e for e in baseline["entities"]}
    new_lookup = {e["identity"]: e for e in current["entities"]}
    mapped: dict[str, tuple[dict, dict | None, dict | None]] = {}
    for key in old.keys() | new.keys():
        before, after = old.get(key), new.get(key)
        entity = new[key] if after is not None else old[key]
        alias = hierarchy(entity, new_lookup if after else old_lookup,
                          current["aliases"], current["scopeAlias"])
        if alias in mapped:
            fail("duplicate_identity")
        mapped[alias] = (entity, before, after)
    labels = {
        "action": "アクション", "priority": "優先度", "ruleCollectionType": "コレクション種別",
        "destinationAddresses": "宛先アドレス", "destinationFqdns": "宛先 FQDN",
        "destinationIpGroups": "宛先 IP Group", "destinationPorts": "宛先ポート",
        "ipProtocols": "IP プロトコル", "ruleType": "ルール種別",
        "sourceAddresses": "送信元アドレス", "sourceIpGroups": "送信元 IP Group",
        "firewallPolicy": "Firewall Policy 参照", "threatIntelMode": "脅威インテリジェンス モード",
        "sourceKubeSelectorGroups": "送信元 Kubernetes Selector Group",
        "sourceGeoLocations": "送信元地域", "destinationGeoLocations": "宛先地域",
        "targetFqdns": "対象 FQDN", "targetUrls": "対象 URL", "fqdnTags": "FQDN タグ",
        "webCategories": "Web カテゴリ", "protocols": "プロトコル",
        "translatedAddress": "変換先アドレス", "translatedFqdn": "変換先 FQDN",
        "translatedPort": "変換先ポート", "terminateTLS": "TLS 終端",
    }
    kind_labels = {"firewall": "Firewall", "policy": "Firewall Policy", "group": "ルール コレクション グループ",
                   "collection": "ルール コレクション"}
    rule_labels = {"NetworkRule": "ネットワーク ルール", "ApplicationRule": "アプリケーション ルール",
                   "NatRule": "NAT ルール"}
    actions = {"added": "追加", "removed": "削除", "modified": "変更"}

    def kind_label(entity: dict) -> str:
        if entity["kind"] == "rule":
            return rule_labels[entity["values"]["ruleType"]]
        return kind_labels[entity["kind"]]

    def display_value(obj: dict | None, field: str | None) -> str:
        if obj is None:
            return "対象なし"
        if field is None:
            return "対象あり"
        if field not in obj["values"]:
            return "プロパティなし"
        return markdown_text(obj["values"][field], table_cell=True)

    by_target: dict[str, list[dict]] = {}
    for row in result["changes"]:
        by_target.setdefault(row["alias"], []).append(row)
    lines = [
        "# Azure Firewall 構成変更の確認（未投稿）", "",
        "> 機密情報を含むローカル下書きです。共有・投稿前に宛先と内容を確認してください。", "",
        f"比較期間（UTC）: {result['comparison']['baseline']} ～ {result['comparison']['current']}", "",
        "## 検出した変更", "",
        f"変更対象: **{len(by_target)} 件** / 差分: **{len(result['changes'])} 行**", "",
    ]
    previous_path: list[str] = []
    for alias in sorted(by_target, key=lambda value: value.split("/")):
        path = alias.split("/")
        for depth in range(2, len(path) + 1):
            prefix = path[:depth]
            if prefix == previous_path[:depth]:
                continue
            node, _, _ = mapped["/".join(prefix)]
            heading = "#" * (depth + 1)
            lines.extend([f"{heading} {kind_label(node)} {entity_name(node)}", ""])
        previous_path = path

        entity, before, after = mapped[alias]
        kind = entity["kind"]
        subject = kind_label(entity)
        if kind == "collection":
            items = current["entities"] if after else baseline["entities"]
            rule_types = {r["values"].get("ruleType") for r in items
                          if r["kind"] == "rule" and r["parent"] == entity["identity"]}
            if len(rule_types) == 1:
                subject = f"{rule_labels[next(iter(rule_types))]} コレクション"
        change_description = "追加されました" if before is None else "削除されました" if after is None else "変更されました"
        lines.extend([f"{subject}が{change_description}。", f"別名: {markdown_text(alias)}", "",
                      "| 項目 | 変更種別 | 変更前 | 変更後 |", "| --- | --- | --- | --- |"])
        fields = {NESTED_PATH.get((kind, f), FIELD_PATH[kind] + "." + f): f for f in RESOURCE_FIELDS[kind]}

        for row in by_target[alias]:
            field = fields.get(row["armPath"])
            label = labels[field] if field is not None else "対象"
            lines.append(f"| {label} | {actions[row['changeType']]} | "
                         f"{display_value(before, field)} | {display_value(after, field)} |")
            lines.append(f"| ARM パス | {markdown_text(row['armPath'], table_cell=True)} | "
                         f"変更キー | {markdown_text(row['changeKey'], table_cell=True)} |")
        lines.append("")
    lines.extend([
        "## 確認事項", "",
        "- 上記は検出済みの変更です。意図した変更か、影響範囲と設定値を確認してください。",
        "- 既存 Azure Portal 画面の具体的な表示項目・経路は未確認です。作成画面から推測していません。",
        "- 設定値中の機密情報を完全には検出できません。共有前に必ず内容を確認してください。",
        "- 参考（構成の階層。Portal の画面表示の根拠ではありません）: "
        "[Azure Firewall Policy rule sets](https://learn.microsoft.com/azure/firewall/policy-rule-sets)",
        "", "## 証跡", "",
        f"- 比較元: `{prior_ref}`", f"- 今回: `{current_ref}`", "",
    ])
    return "\n".join(lines)


def write_existing_draft(root: Path, subscription: str, resource_group: str, ref: str) -> None:
    subscription, resource_group = validate_scope(subscription, resource_group)
    if not re.fullmatch(r"run-[0-9a-f]{32}", ref):
        fail("invalid_run_reference")
    scope_hash = scope_hash_for(subscription, resource_group)
    scope_dir = scope_directory(root, subscription, resource_group)
    with locked_scope(scope_dir):
        if legacy_runs(root, scope_hash):
            fail("migration_required")
        runs = [p for p in scope_dir.iterdir() if p.name != ".lock"]
        matches = [p for p in runs if p.is_dir() and not p.is_symlink() and run_token(p.name) == ref]
        if len(matches) != 1:
            fail("invalid_run_reference")
        current_dir = matches[0]
        marker = load_json(current_dir / "complete.json")
        if marker != {"version": VERSION, "resultStatus": "changes_detected"}:
            fail("no_changes_for_draft")
        result = load_json(current_dir / "result.json")
        validate_result(result)
        current = validate_snapshot(load_json(current_dir / "snapshot.json"), scope_hash)
        candidates = []
        for directory in runs:
            if directory.is_symlink() or not directory.is_dir():
                fail("invalid_store_path")
            if directory == current_dir:
                continue
            candidate_ref = run_token(directory.name)
            if not (directory / "complete.json").is_file():
                continue
            candidate_data = load_json(directory / "snapshot.json")
            if not compatible_snapshot(candidate_data):
                continue
            candidate = validate_snapshot(candidate_data, scope_hash)
            if candidate["endedAt"] == result["comparison"]["baseline"]:
                candidate_marker = load_json(directory / "complete.json")
                candidate_result = load_json(directory / "result.json")
                validate_result(candidate_result)
                if candidate_marker != {"version": VERSION, "resultStatus": candidate_result["status"]} or (
                    candidate_result["comparison"]["current"] != candidate["endedAt"]
                    or candidate_result["status"] not in {"no_baseline", "no_changes", "changes_detected"}
                ):
                    fail("invalid_record")
                if compare(candidate, current, candidate_ref, ref) == result:
                    candidates.append((candidate, candidate_ref))
        if len(candidates) != 1:
            fail("ambiguous_baseline")
        baseline, prior_ref = candidates[0]
        write_text(current_dir / "issue-draft.md", render_draft(result, baseline, current, prior_ref, ref))


def run_audit(root: Path, subscription: str, resource_group: str, fetch=arm_get) -> dict:
    subscription, resource_group = validate_scope(subscription, resource_group)
    scope_hash = scope_hash_for(subscription, resource_group)
    scope_dir = scope_directory(root, subscription, resource_group)
    with locked_scope(scope_dir):
        if legacy_runs(root, scope_hash):
            fail("migration_required")
        baseline, prior_ref = baseline_for(scope_dir, scope_hash)
        started = now()
        ref = "run-" + uuid.uuid4().hex
        run_dir = checked_child(scope_dir, timestamped_run(started, ref))
        run_dir.mkdir()
        pending = []
        try:
            entities = collect(subscription, resource_group, fetch)
            validate_entities(entities)
            ended = now()
            scope_alias, aliases = allocate_aliases(entities, baseline)
            snapshot = {
                "version": VERSION, "apiVersion": API_VERSION, "scopeHash": scope_hash,
                "scopeAlias": scope_alias, "startedAt": started, "endedAt": ended,
                "aliases": aliases, "entities": entities,
            }
            validate_snapshot(snapshot, scope_hash)
            write_json(run_dir / "snapshot.json", snapshot)
            result = compare(baseline, snapshot, prior_ref, ref)
            validate_result(result)
            pending.append(run_dir / "result.json")
            write_json(run_dir / "result.json", result)
            if result["status"] == "changes_detected":
                pending.append(run_dir / "issue-draft.md")
                write_text(run_dir / "issue-draft.md", render_draft(result, baseline, snapshot, prior_ref, ref))
            pending.append(run_dir / "complete.json")
            write_json(run_dir / "complete.json", {"version": VERSION, "resultStatus": result["status"]})
            return result
        except (AuditError, OSError, ValueError, TypeError) as exc:
            for path in reversed(pending):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            error = str(exc) if isinstance(exc, AuditError) else "local_operation_failed"
            try:
                write_json(run_dir / "failed.json", {"version": VERSION, "status": "indeterminate", "error": error})
            except (AuditError, OSError):
                pass
            raise


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Azure Firewall configuration audit")
    parser.add_argument("--approved", action="store_true", help="Confirm scope, read access and local storage")
    parser.add_argument("--external-store", type=Path, help="Pre-approved external private evidence directory")
    parser.add_argument("--confirm-external", action="store_true", help="Confirm external evidence storage")
    parser.add_argument("--migrate-only", action="store_true", help="Move legacy records without Azure access")
    parser.add_argument("--draft-run", help="Create a local Issue draft for a completed run; no Azure access")
    args = parser.parse_args()
    try:
        if not args.approved or (args.external_store is not None and not args.confirm_external):
            fail("approval_required")
        subscription = os.environ.get("AUDIT_SUBSCRIPTION_ID", "")
        resource_group = os.environ.get("AUDIT_RESOURCE_GROUP", "")
        validate_scope(subscription, resource_group)
        store = verify_store(args.external_store or DEFAULT_STORE, args.external_store is not None)
        if args.migrate_only:
            count = migrate_legacy(store, subscription, resource_group)
            print(json.dumps({"status": "migration_complete", "migrated": count}))
            return 0
        if args.draft_run:
            write_existing_draft(store, subscription, resource_group, args.draft_run)
            print(json.dumps({"status": "draft_created", "run": args.draft_run}))
            return 0
        result = run_audit(store, subscription, resource_group)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except AuditError as exc:
        print(json.dumps({"version": VERSION, "status": "indeterminate", "error": str(exc)}))
        return 1
    except (OSError, ValueError, TypeError):
        print(json.dumps({"version": VERSION, "status": "indeterminate", "error": "local_operation_failed"}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
