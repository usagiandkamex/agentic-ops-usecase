"""Focused tests; no Azure requests are made."""
import copy
import contextlib
from http.client import HTTPResponse, IncompleteRead
import io
import json
import shutil
import subprocess
import sys
import tempfile
import traceback
import unittest
import uuid
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit


SUB = str(uuid.UUID(int=0))
GROUP = "test-rg"


def resources():
    base = f"/subscriptions/{SUB}/resourceGroups/{GROUP}/providers/Microsoft.Network"
    policy = base + "/firewallPolicies/policy"
    return {
        "azureFirewalls": [{"name": "firewall", "id": base + "/azureFirewalls/firewall",
                            "properties": {"firewallPolicy": {"id": policy}}}],
        "firewallPolicies": [{"name": "policy", "id": policy, "properties": {"threatIntelMode": "Alert"}}],
        "ruleCollectionGroups": [{
            "name": "group", "id": policy + "/ruleCollectionGroups/group",
            "properties": {"priority": 100, "ruleCollections": [{
                "name": "collection", "priority": 200, "ruleCollectionType": "FirewallPolicyFilterRuleCollection",
                "action": {"type": "Allow"}, "rules": [{
                    "name": "rule", "ruleType": "NetworkRule", "sourceAddresses": ["a", "b"],
                    "destinationPorts": ["443"], "ipProtocols": ["TCP"],
                }],
            }]},
        }],
    }


def fetcher(data):
    def fetch(url, subscription):
        assert subscription == SUB
        key = urlsplit(url).path.rsplit("/", 1)[-1]
        return {"value": copy.deepcopy(data[key])}
    return fetch


class AuditTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.data = resources()

    def run_snapshot(self):
        return audit.run_audit(self.root, SUB, GROUP, fetcher(self.data))

    def scope_dir(self):
        return self.root / ("sub-" + SUB) / ("rg-" + GROUP)

    def test_initial_and_unchanged_with_reordered_set(self):
        first = self.run_snapshot()
        self.assertEqual(first["status"], "no_baseline")
        self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"][0]["sourceAddresses"].reverse()
        second = self.run_snapshot()
        self.assertEqual(second["status"], "no_changes")
        self.assertEqual(second["changes"], [])

    def test_added_removed_modified_and_stable_keys(self):
        self.run_snapshot()
        rule = self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"][0]
        rule["destinationPorts"] = ["80"]
        rule["destinationFqdns"] = ["example.invalid"]
        del rule["ipProtocols"]
        second = self.run_snapshot()
        rows = second["changes"]
        self.assertEqual(second["status"], "changes_detected")
        self.assertEqual({r["changeType"] for r in rows}, {"added", "removed", "modified"})
        self.assertTrue(all("example.invalid" not in json.dumps(r) for r in rows))
        audit.validate_result(second)
        aliases = {r["alias"] for r in rows}
        self.assertEqual(len(aliases), 1)

    def test_draft_contains_names_values_and_distinguishes_changes(self):
        self.run_snapshot()
        collection = self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]
        rule = collection["rules"][0]
        rule["destinationPorts"] = ["80"]
        rule["destinationFqdns"] = ["example.invalid"]
        del rule["ipProtocols"]
        result = self.run_snapshot()
        ref = next(row["evidence"]["current"] for row in result["changes"] if row["evidence"]["current"])
        draft = next(self.scope_dir().glob("*-" + ref)) / "issue-draft.md"
        text = draft.read_text(encoding="utf-8")
        for expected in ("ネットワーク ルール", "変更", "追加", "削除", "example.invalid", "443", "80",
                         "TCP", "既存 Azure Portal", "未確認", "Firewall Policy"):
            self.assertIn(expected, text)
        self.assertIn("Firewall Policy `policy`", text)
        self.assertIn("コレクション `collection`", text)
        self.assertIn("ルール `rule`", text)
        self.assertRegex(text, r"別名: `scope-[0-9a-f]+/policy-")
        self.assertNotIn("&quot;", text)

    def test_draft_groups_changes_under_shared_parent_headings(self):
        groups = self.data["ruleCollectionGroups"]
        second_group = copy.deepcopy(groups[0])
        second_group["name"] = "other-group"
        second_group["id"] = second_group["id"].removesuffix("/group") + "/other-group"
        groups.append(second_group)
        first_collection, second_collection = [group["properties"]["ruleCollections"][0] for group in groups]
        removed = dict(first_collection["rules"][0], name="removed-rule")
        first_collection["rules"].append(removed)
        self.run_snapshot()

        self.data["azureFirewalls"][0]["properties"].pop("firewallPolicy")
        first_collection["action"]["type"] = "Deny"
        first_collection["rules"][0]["destinationPorts"] = ["80"]
        first_collection["rules"].remove(removed)
        second_collection["rules"][0]["destinationPorts"] = ["8080"]
        result = self.run_snapshot()
        ref = next(row["evidence"]["current"] for row in result["changes"] if row["evidence"]["current"])
        draft = (next(self.scope_dir().glob("*-" + ref)) / "issue-draft.md").read_text(encoding="utf-8")

        headings = [line for line in draft.splitlines() if line.startswith("###")]
        self.assertEqual(headings, [
            "### Firewall `firewall`",
            "### Firewall Policy `policy`",
            "#### ルール コレクション グループ `group`",
            "##### ルール コレクション `collection`",
            "###### ネットワーク ルール `removed-rule`",
            "###### ネットワーク ルール `rule`",
            "#### ルール コレクション グループ `other-group`",
            "##### ルール コレクション `collection`",
            "###### ネットワーク ルール `rule`",
        ])
        self.assertIn(f"変更対象: **5 件** / 差分: **{len(result['changes'])} 行**", draft)
        self.assertIn('`["8080"]`', draft.split("#### ルール コレクション グループ `other-group`", 1)[1])
        self.assertEqual(draft.count("| 項目 | 変更種別 | 変更前 | 変更後 |"), 5)
        for row in result["changes"]:
            self.assertEqual(draft.count(audit.markdown_text(row["changeKey"], table_cell=True)), 1)

    def test_draft_separates_network_and_application_rule_changes_in_one_group(self):
        collections = self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"]
        network = collections[0]["rules"][0]
        application = {"name": "web-rule", "ruleType": "ApplicationRule", "targetFqdns": ["old.example.invalid"]}
        collections.append(dict(collections[0], name="web-collection", rules=[application]))
        self.run_snapshot()

        network["destinationPorts"] = ["9443"]
        application["targetFqdns"] = ["new.example.invalid"]
        result = self.run_snapshot()
        ref = result["changes"][0]["evidence"]["current"]
        draft = (next(self.scope_dir().glob("*-" + ref)) / "issue-draft.md").read_text(encoding="utf-8")

        self.assertIn("変更対象: **2 件** / 差分: **2 行**", draft)
        network_block, application_block = draft.split("##### ルール コレクション `web-collection`")
        self.assertIn("###### ネットワーク ルール `rule`", network_block)
        self.assertIn('`["9443"]`', network_block)
        self.assertNotIn("new.example.invalid", network_block)
        self.assertIn("###### アプリケーション ルール `web-rule`", application_block)
        self.assertIn('`["new.example.invalid"]`', application_block)
        self.assertNotIn('`["9443"]`', application_block)

    def test_old_snapshots_draft_can_be_regenerated_without_overwrite(self):
        self.run_snapshot()
        baseline_dir = next(self.scope_dir().glob("*-run-*"))
        snapshot_path = baseline_dir / "snapshot.json"
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        for entity in snapshot["entities"]:
            entity.pop("displayName")
        snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
        self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"] = []
        result = self.run_snapshot()
        ref = result["changes"][0]["evidence"]["baseline"]
        current_dir = next(p for p in self.scope_dir().glob("*-run-*") if audit.run_token(p.name) != ref)
        current_ref = audit.run_token(current_dir.name)
        draft = current_dir / "issue-draft.md"
        self.assertIn("大文字・小文字は未確認", draft.read_text(encoding="utf-8"))
        draft.unlink()
        audit.write_existing_draft(self.root, SUB, GROUP, current_ref)
        self.assertIn("大文字・小文字は未確認", draft.read_text(encoding="utf-8"))
        with self.assertRaisesRegex(audit.AuditError, "record_exists"):
            audit.write_existing_draft(self.root, SUB, GROUP, current_ref)

    def test_draft_rejects_tampered_result(self):
        self.run_snapshot()
        self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"][0]["destinationPorts"] = ["80"]
        result = self.run_snapshot()
        ref = result["changes"][0]["evidence"]["current"]
        current_dir = next(self.scope_dir().glob("*-" + ref))
        draft = current_dir / "issue-draft.md"
        draft.unlink()
        result_path = current_dir / "result.json"
        result["changes"][0]["changeType"] = "removed"
        result_path.write_text(json.dumps(result), encoding="utf-8")
        with self.assertRaises(audit.AuditError):
            audit.write_existing_draft(self.root, SUB, GROUP, ref)
        self.assertFalse(draft.exists())

    def test_draft_rejects_missing_completed_baseline(self):
        self.run_snapshot()
        baseline_dir = next(self.scope_dir().glob("*-run-*"))
        self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"][0]["destinationPorts"] = ["80"]
        result = self.run_snapshot()
        ref = result["changes"][0]["evidence"]["current"]
        draft = next(self.scope_dir().glob("*-" + ref)) / "issue-draft.md"
        draft.unlink()
        (baseline_dir / "complete.json").unlink()
        with self.assertRaisesRegex(audit.AuditError, "ambiguous_baseline"):
            audit.write_existing_draft(self.root, SUB, GROUP, ref)
        self.assertFalse(draft.exists())

    def test_draft_rejects_missing_alias_for_deleted_entity_without_leaking_identity(self):
        self.run_snapshot()
        self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"] = []
        result = self.run_snapshot()
        ref = result["changes"][0]["evidence"]["baseline"]
        current_dir = next(p for p in self.scope_dir().glob("*-run-*") if audit.run_token(p.name) != ref)
        current_ref = audit.run_token(current_dir.name)
        draft = current_dir / "issue-draft.md"
        draft.unlink()
        snapshot_path = current_dir / "snapshot.json"
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        deleted_alias = next(key for key in snapshot["aliases"] if key.startswith("rule|"))
        del snapshot["aliases"][deleted_alias]
        snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.dict("os.environ", {"AUDIT_SUBSCRIPTION_ID": SUB, "AUDIT_RESOURCE_GROUP": GROUP}), \
             mock.patch.object(sys, "argv", ["audit.py", "--approved", "--draft-run", current_ref]), \
             mock.patch.object(audit, "verify_store", return_value=self.root), \
             contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.assertEqual(audit.main(), 1)
        self.assertEqual(json.loads(stdout.getvalue()),
                         {"version": 1, "status": "indeterminate", "error": "invalid_record"})
        self.assertEqual(stderr.getvalue(), "")
        self.assertFalse(draft.exists())

    def test_draft_skips_incompatible_snapshots_but_rejects_invalid_versions(self):
        self.run_snapshot()
        baseline_dir = next(self.scope_dir().glob("*-run-*"))
        self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"][0]["destinationPorts"] = ["80"]
        result = self.run_snapshot()
        ref = result["changes"][0]["evidence"]["current"]
        draft = next(self.scope_dir().glob("*-" + ref)) / "issue-draft.md"
        draft.unlink()
        incompatible = self.scope_dir() / ("run-" + uuid.uuid4().hex)
        shutil.copytree(baseline_dir, incompatible)
        snapshot_path = incompatible / "snapshot.json"
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        for field, value in (("version", audit.VERSION + 1), ("apiVersion", "old"), ("version", True)):
            with self.subTest(field=field, value=value):
                changed = dict(snapshot, **{field: value})
                snapshot_path.write_text(json.dumps(changed), encoding="utf-8")
                if value is True:
                    with self.assertRaisesRegex(audit.AuditError, "invalid_record"):
                        audit.write_existing_draft(self.root, SUB, GROUP, ref)
                    self.assertFalse(draft.exists())
                else:
                    audit.write_existing_draft(self.root, SUB, GROUP, ref)
                    self.assertTrue(draft.exists())
                    draft.unlink()

    def test_hierarchy_lookups_are_reused_for_each_snapshot(self):
        self.run_snapshot()
        baseline_dir = next(self.scope_dir().glob("*-run-*"))
        self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"] = []
        result = self.run_snapshot()
        current_dir = next(p for p in self.scope_dir().glob("*-run-*") if p != baseline_dir)
        current_ref = audit.run_token(current_dir.name)
        baseline = json.loads((baseline_dir / "snapshot.json").read_text(encoding="utf-8"))
        current = json.loads((current_dir / "snapshot.json").read_text(encoding="utf-8"))
        prior_ref = audit.run_token(baseline_dir.name)
        with mock.patch.object(audit, "hierarchy", wraps=audit.hierarchy) as hierarchy:
            self.assertEqual(audit.compare(baseline, current, prior_ref, current_ref), result)
            lookups = [call.args[1] for call in hierarchy.call_args_list]
            self.assertEqual(len({id(lookup) for lookup in lookups}), 2)
            self.assertTrue(all(isinstance(lookup, dict) for lookup in lookups))
        with mock.patch.object(audit, "hierarchy", wraps=audit.hierarchy) as hierarchy:
            audit.render_draft(result, baseline, current, prior_ref, current_ref)
            calls_per_pass = len(baseline["entities"])
            for calls in (hierarchy.call_args_list[:calls_per_pass], hierarchy.call_args_list[calls_per_pass:]):
                self.assertEqual(len({id(call.args[1]) for call in calls}), 2)

    def test_display_name_case_is_preserved_but_not_compared(self):
        self.run_snapshot()
        rule = self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"][0]
        rule["name"] = "RULE"
        self.assertEqual(self.run_snapshot()["status"], "no_changes")
        rule["destinationPorts"] = ["80"]
        result = self.run_snapshot()
        ref = result["changes"][0]["evidence"]["current"]
        draft = (next(self.scope_dir().glob("*-" + ref)) / "issue-draft.md").read_text(encoding="utf-8")
        self.assertIn("RULE", draft)

    def test_draft_escapes_untrusted_markdown_and_masks_sensitive_values(self):
        self.run_snapshot()
        rule = self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"][0]
        rule["destinationFqdns"] = ["<img src=x>|`[link](https://example.invalid)"]
        text = self.run_snapshot()
        ref = text["changes"][0]["evidence"]["current"]
        draft = (next(self.scope_dir().glob("*-" + ref)) / "issue-draft.md").read_text(encoding="utf-8")
        self.assertIn(r'| ``["<img src=x>\|`[link](https://example.invalid)"]`` |', draft)
        self.assertEqual(audit.markdown_text("`name`"), "`` `name` ``")
        self.assertEqual(audit.markdown_text("line\n|next", table_cell=True), r"`line\n\|next`")
        self.assertNotIn("sensitive", audit.markdown_text("https://example.invalid/?sig=sensitive"))

    def test_no_draft_for_no_baseline_or_unchanged(self):
        self.run_snapshot()
        self.run_snapshot()
        self.assertFalse(list(self.scope_dir().glob("*-run-*/issue-draft.md")))

    def test_change_key_is_stable_across_repeated_changes(self):
        self.run_snapshot()
        rule = self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"][0]
        rule["destinationPorts"] = ["80"]
        first = self.run_snapshot()["changes"][0]["changeKey"]
        rule["destinationPorts"] = ["443"]
        self.run_snapshot()
        rule["destinationPorts"] = ["80"]
        second = self.run_snapshot()["changes"][0]["changeKey"]
        self.assertEqual(first, second)

    def test_deletion_after_complete_listing(self):
        self.run_snapshot()
        self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"] = []
        result = self.run_snapshot()
        self.assertTrue(result["changes"])
        self.assertTrue(all(r["changeType"] == "removed" for r in result["changes"]))

    def test_nested_arm_paths_and_no_overwrite(self):
        self.run_snapshot()
        self.data["azureFirewalls"][0]["properties"]["firewallPolicy"]["id"] += "-changed"
        collection = self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]
        collection["action"]["type"] = "Deny"
        paths = {r["armPath"] for r in self.run_snapshot()["changes"]}
        self.assertIn("properties.firewallPolicy.id", paths)
        self.assertIn("properties.ruleCollections[].action.type", paths)
        existing = self.root / "existing.json"
        existing.write_text("unchanged", encoding="utf-8")
        with self.assertRaises(audit.AuditError):
            audit.write_json(existing, {})
        self.assertEqual(existing.read_text(encoding="utf-8"), "unchanged")

    def test_failed_fetch_does_not_replace_baseline(self):
        first = self.run_snapshot()
        broken = copy.deepcopy(self.data)
        broken["ruleCollectionGroups"][0]["properties"].pop("ruleCollections")
        with self.assertRaises(audit.AuditError):
            audit.run_audit(self.root, SUB, GROUP, fetcher(broken))
        scope = self.scope_dir()
        failed = [run / "failed.json" for run in scope.glob("*-run-*") if (run / "failed.json").exists()]
        self.assertEqual(len(failed), 1)
        self.assertNotIn(GROUP, failed[0].read_text(encoding="utf-8"))
        later = self.run_snapshot()
        self.assertEqual(later["status"], "no_changes")
        self.assertEqual(later["comparison"]["baseline"], first["comparison"]["current"])

    def test_completion_write_failure_removes_uncommitted_artifacts(self):
        first = self.run_snapshot()
        self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"][0]["destinationPorts"] = ["80"]
        entities = audit.collect(SUB, GROUP, fetcher(self.data))
        write_json = audit.write_json
        for after_write in (False, True):
            with self.subTest(after_write=after_write):
                def failing_write(path, value):
                    if path.name == "complete.json":
                        if after_write:
                            write_json(path, value)
                        raise OSError("sensitive local error")
                    write_json(path, value)

                stdout, stderr = io.StringIO(), io.StringIO()
                before = set(self.scope_dir().glob("*-run-*"))
                with mock.patch.dict("os.environ", {"AUDIT_SUBSCRIPTION_ID": SUB, "AUDIT_RESOURCE_GROUP": GROUP}), \
                     mock.patch.object(sys, "argv", ["audit.py", "--approved"]), \
                     mock.patch.object(audit, "verify_store", return_value=self.root), \
                     mock.patch.object(audit, "collect", return_value=entities), \
                     mock.patch.object(audit, "write_json", side_effect=failing_write), \
                     contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    self.assertEqual(audit.main(), 1)
                expected = {"version": 1, "status": "indeterminate", "error": "local_operation_failed"}
                self.assertEqual(json.loads(stdout.getvalue()), expected)
                self.assertEqual(stderr.getvalue(), "")
                (failed_run,) = set(self.scope_dir().glob("*-run-*")) - before
                self.assertEqual({p.name for p in failed_run.iterdir()}, {"snapshot.json", "failed.json"})
                self.assertEqual(json.loads((failed_run / "failed.json").read_text(encoding="utf-8")), expected)
                baseline, _ = audit.baseline_for(self.scope_dir(), audit.scope_hash_for(SUB, GROUP))
                self.assertEqual(baseline["endedAt"], first["comparison"]["current"])

    def test_draft_render_failure_removes_result(self):
        self.run_snapshot()
        self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"][0]["destinationPorts"] = ["80"]
        with mock.patch.object(audit, "render_draft", side_effect=audit.AuditError("invalid_record")):
            with self.assertRaisesRegex(audit.AuditError, "^invalid_record$"):
                self.run_snapshot()
        (failed,) = self.scope_dir().glob("*-run-*/failed.json")
        self.assertEqual({p.name for p in failed.parent.iterdir()}, {"snapshot.json", "failed.json"})

    def test_incomplete_run_not_promoted(self):
        first = self.run_snapshot()
        scope = self.scope_dir()
        (scope / ("run-" + uuid.uuid4().hex)).mkdir()
        later = self.run_snapshot()
        self.assertEqual(later["comparison"]["baseline"], first["comparison"]["current"])

    def test_baseline_rejects_mismatched_comparison_time_in_any_completed_record(self):
        self.run_snapshot()
        first_dir = next(self.scope_dir().glob("*-run-*"))
        self.run_snapshot()
        result_path = first_dir / "result.json"
        result = json.loads(result_path.read_text(encoding="utf-8"))
        result["comparison"]["current"] = "2000-01-01T00:00:00.000000Z"
        result_path.write_text(json.dumps(result), encoding="utf-8")
        with self.assertRaisesRegex(audit.AuditError, "invalid_record"):
            self.run_snapshot()

    def test_baseline_skips_incompatible_snapshot_before_marker_validation(self):
        first = self.run_snapshot()
        baseline_dir = next(self.scope_dir().glob("*-run-*"))
        incompatible = self.scope_dir() / ("run-" + uuid.uuid4().hex)
        shutil.copytree(baseline_dir, incompatible)
        snapshot_path = incompatible / "snapshot.json"
        marker_path = incompatible / "complete.json"
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
        for field, value in (("version", audit.VERSION + 1), ("apiVersion", "old")):
            with self.subTest(field=field):
                snapshot_path.write_text(json.dumps(dict(snapshot, **{field: value})), encoding="utf-8")
                marker_path.write_text(json.dumps(dict(marker, version=audit.VERSION + 1)), encoding="utf-8")
                selected, _ = audit.baseline_for(self.scope_dir(), audit.scope_hash_for(SUB, GROUP))
                self.assertEqual(selected["endedAt"], first["comparison"]["current"])
        snapshot_path.write_text(json.dumps(dict(snapshot, version=True)), encoding="utf-8")
        with self.assertRaisesRegex(audit.AuditError, "^invalid_record$"):
            audit.baseline_for(self.scope_dir(), audit.scope_hash_for(SUB, GROUP))
        snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
        with self.assertRaisesRegex(audit.AuditError, "^invalid_record$"):
            audit.baseline_for(self.scope_dir(), audit.scope_hash_for(SUB, GROUP))

    def test_baseline_tie_breaks_by_run_reference(self):
        fixed = "2026-12-17T02:19:00.000000Z"
        with mock.patch.object(audit, "now", return_value=fixed):
            self.run_snapshot()
            self.run_snapshot()
        runs = list(self.scope_dir().glob("*-run-*"))
        expected = max(audit.run_token(run.name) for run in runs)
        snapshot, ref = audit.baseline_for(self.scope_dir(), audit.scope_hash_for(SUB, GROUP))
        self.assertEqual(snapshot["endedAt"], fixed)
        self.assertEqual(ref, expected)

    def test_duplicate_entity_and_unknown_rule_type_fail(self):
        self.data["azureFirewalls"] *= 2
        with self.assertRaises(audit.AuditError):
            self.run_snapshot()
        self.data = resources()
        self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"][0]["ruleType"] = "Unknown"
        with self.assertRaises(audit.AuditError):
            self.run_snapshot()

    def test_baseline_rejects_cross_kind_identity_collision(self):
        self.run_snapshot()
        snapshot_path = next(self.scope_dir().glob("*-run-*/snapshot.json"))
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        policy = next(e for e in snapshot["entities"] if e["kind"] == "policy")
        group = next(e for e in snapshot["entities"] if e["kind"] == "group")
        collection = next(e for e in snapshot["entities"] if e["kind"] == "collection")
        collection["parent"] = policy["identity"]
        group["identity"] = policy["identity"]
        group["parent"] = policy["identity"]
        group.pop("displayName")
        snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.dict("os.environ", {"AUDIT_SUBSCRIPTION_ID": SUB, "AUDIT_RESOURCE_GROUP": GROUP}), \
             mock.patch.object(sys, "argv", ["audit.py", "--approved"]), \
             mock.patch.object(audit, "verify_store", return_value=self.root), \
             contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.assertEqual(audit.main(), 1)
        self.assertEqual(json.loads(stdout.getvalue()),
                         {"version": 1, "status": "indeterminate", "error": "duplicate_identity"})
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(len(list(self.scope_dir().glob("*-run-*"))), 1)

    def test_next_link_validation_and_loop(self):
        url = audit.list_url(SUB, GROUP, "firewall")
        with self.assertRaises(audit.AuditError):
            audit.list_all(url, SUB, lambda *_: {"value": [], "nextLink": "https://example.invalid/"})
        with self.assertRaises(audit.AuditError):
            audit.list_all(url, SUB, lambda *_: {"value": [], "nextLink": url})
        next_url = url + "&$skiptoken=one"
        pages = {url: {"value": [], "nextLink": next_url}, next_url: {"value": []}}
        self.assertEqual(audit.list_all(url, SUB, lambda u, _: pages[u]), [])

    def test_get_uses_auth_header_not_cli_url_and_does_not_redirect(self):
        url = audit.list_url(SUB, GROUP, "firewall") + "&$skiptoken=opaque"
        token = mock.Mock(returncode=0, stdout="local-token\n")
        response = contextlib.nullcontext(io.BytesIO(b'{"value": []}'))
        opener = mock.Mock()
        opener.open.return_value = response
        with mock.patch.object(audit.shutil, "which", return_value="az"), \
             mock.patch.object(audit.subprocess, "run", return_value=token) as cli, \
             mock.patch.object(audit, "build_opener", return_value=opener) as factory:
            self.assertEqual(audit.arm_get(url, SUB), {"value": []})
        self.assertNotIn(url, cli.call_args.args[0])
        self.assertNotIn("local-token", cli.call_args.args[0])
        self.assertIsInstance(factory.call_args.args[0], audit.NoRedirect)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer local-token")

    def test_arm_get_recovers_on_third_attempt_with_same_url(self):
        url = audit.list_url(SUB, GROUP, "firewall") + "&$skiptoken=opaque"
        opener = mock.Mock()
        opener.open.side_effect = [
            HTTPError(url, 429, "throttled", {"Retry-After": "5"}, None),
            TimeoutError,
            contextlib.nullcontext(io.BytesIO(b'{"value": []}')),
        ]
        with mock.patch.object(audit.shutil, "which", return_value="az"), \
             mock.patch.object(audit, "azure_token", return_value="local-token") as token, \
             mock.patch.object(audit, "build_opener", return_value=opener), \
             mock.patch.object(audit.time, "sleep") as sleep:
            self.assertEqual(audit.arm_get(url, SUB), {"value": []})
        token.assert_called_once_with("az", SUB)
        self.assertEqual([call.args[0].full_url for call in opener.open.call_args_list], [url] * 3)
        self.assertEqual(sleep.call_args_list, [mock.call(5), mock.call(2)])

    def test_arm_get_retries_incomplete_read(self):
        url = audit.list_url(SUB, GROUP, "firewall")
        opener = mock.Mock()
        opener.open.side_effect = [
            IncompleteRead(b"partial"),
            contextlib.nullcontext(io.BytesIO(b'{"value": []}')),
        ]
        with mock.patch.object(audit.shutil, "which", return_value="az"), \
             mock.patch.object(audit, "azure_token", return_value="local-token"), \
             mock.patch.object(audit, "build_opener", return_value=opener), \
             mock.patch.object(audit.time, "sleep") as sleep:
            self.assertEqual(audit.arm_get(url, SUB), {"value": []})
        self.assertEqual(opener.open.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_bad_http_status_line_is_anonymous_cli_error(self):
        def malformed_response(*args, **kwargs):
            socket = mock.Mock()
            socket.makefile.return_value = io.BytesIO(b"sensitive-response\r\n")
            HTTPResponse(socket).begin()

        opener = mock.Mock()
        opener.open.side_effect = malformed_response
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.dict("os.environ", {"AUDIT_SUBSCRIPTION_ID": SUB, "AUDIT_RESOURCE_GROUP": GROUP}), \
             mock.patch.object(sys, "argv", ["audit.py", "--approved"]), \
             mock.patch.object(audit, "verify_store", return_value=self.root), \
             mock.patch.object(audit.shutil, "which", return_value="az"), \
             mock.patch.object(audit, "azure_token", return_value="local-token"), \
             mock.patch.object(audit, "build_opener", return_value=opener), \
             mock.patch.object(audit.time, "sleep") as sleep, \
             contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.assertEqual(audit.main(), 1)
        expected = {"version": 1, "status": "indeterminate", "error": "arm_request_failed"}
        self.assertEqual(json.loads(stdout.getvalue()), expected)
        self.assertEqual(stderr.getvalue(), "")
        opener.open.assert_called_once()
        sleep.assert_not_called()
        (failed,) = self.scope_dir().glob("*/failed.json")
        self.assertEqual(json.loads(failed.read_text(encoding="utf-8")), expected)
        with mock.patch.object(audit.shutil, "which", return_value="az"), \
             mock.patch.object(audit, "azure_token", return_value="local-token"), \
             mock.patch.object(audit, "build_opener", return_value=opener):
            try:
                audit.arm_get(audit.list_url(SUB, GROUP, "firewall"), SUB)
            except audit.AuditError as exc:
                self.assertNotIn("sensitive-response", "".join(traceback.format_exception(exc)))
            else:
                self.fail("AuditError was not raised")

    def test_exhausted_arm_attempts_report_failure_without_replacing_baseline(self):
        first = self.run_snapshot()
        opener = mock.Mock()
        opener.open.side_effect = TimeoutError("sensitive-response")
        with mock.patch.dict("os.environ", {"AUDIT_SUBSCRIPTION_ID": SUB, "AUDIT_RESOURCE_GROUP": GROUP}), \
             mock.patch.object(sys, "argv", ["audit.py", "--approved"]), \
             mock.patch.object(audit, "verify_store", return_value=self.root), \
             mock.patch.object(audit.shutil, "which", return_value="az"), \
             mock.patch.object(audit, "azure_token", return_value="local-token"), \
             mock.patch.object(audit, "build_opener", return_value=opener), \
             mock.patch.object(audit.time, "sleep") as sleep, \
             mock.patch("builtins.print") as output:
            self.assertEqual(audit.main(), 1)
        expected = {"version": 1, "status": "indeterminate", "error": "arm_request_retries_exhausted"}
        self.assertEqual(json.loads(output.call_args.args[0]), expected)
        self.assertEqual(opener.open.call_count, 3)
        self.assertEqual(sleep.call_args_list, [mock.call(1), mock.call(2)])
        (failed,) = self.scope_dir().glob("*/failed.json")
        self.assertEqual(json.loads(failed.read_text(encoding="utf-8")), expected)
        self.assertEqual({path.name for path in failed.parent.iterdir()}, {"failed.json"})
        self.assertEqual(self.run_snapshot()["comparison"]["baseline"], first["comparison"]["current"])

    def test_cli_token_failure_stops_after_three_attempts(self):
        url = audit.list_url(SUB, GROUP, "firewall")
        failed = mock.Mock(returncode=1, stdout="", stderr="sensitive-response")
        with mock.patch.object(audit.shutil, "which", return_value="az"), \
             mock.patch.object(audit.subprocess, "run", return_value=failed) as cli, \
             mock.patch.object(audit, "build_opener") as opener, \
             mock.patch.object(audit.time, "sleep"):
            with self.assertRaisesRegex(audit.AuditError, "^azure_auth_retries_exhausted$"):
                audit.arm_get(url, SUB)
        self.assertEqual(cli.call_count, 3)
        opener.assert_not_called()

    def test_arm_get_does_not_retry_permanent_failures_or_excessive_wait(self):
        url = audit.list_url(SUB, GROUP, "firewall")
        cases = [
            (HTTPError(url, 403, "denied", {}, None), "arm_request_failed"),
            (HTTPError(url, 429, "throttled", {"Retry-After": "120"}, None), "arm_retry_wait_exceeded"),
            (contextlib.nullcontext(io.BytesIO(b"not-json")), "invalid_arm_response"),
        ]
        for outcome, error in cases:
            with self.subTest(error=error), \
                 mock.patch.object(audit.shutil, "which", return_value="az"), \
                 mock.patch.object(audit, "azure_token", return_value="local-token"), \
                 mock.patch.object(audit, "build_opener") as factory, \
                 mock.patch.object(audit.time, "sleep") as sleep:
                opener = factory.return_value
                opener.open.side_effect = [outcome]
                with self.assertRaisesRegex(audit.AuditError, f"^{error}$"):
                    audit.arm_get(url, SUB)
                opener.open.assert_called_once()
                sleep.assert_not_called()

    def test_unsupported_collection_and_wrong_rule_fields_fail(self):
        collection = self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]
        collection["rules"][0]["targetFqdns"] = ["example.invalid"]
        with self.assertRaises(audit.AuditError):
            self.run_snapshot()
        del collection["rules"][0]["targetFqdns"]
        collection["ruleCollectionType"] = "Unexpected"
        with self.assertRaises(audit.AuditError):
            self.run_snapshot()

    def test_inconsistent_result_rejected(self):
        invalid = {"version": 1, "status": "indeterminate", "comparison": {"baseline": None, "current": None},
                   "changes": [{"changeType": "removed"}]}
        with self.assertRaises(audit.AuditError):
            audit.validate_result(invalid)

    def test_external_store_rejects_repo_and_resolves_links(self):
        with self.assertRaises(audit.AuditError):
            audit.verify_store(audit.REPO, True)
        self.assertEqual(audit.verify_store(self.root, True), self.root.resolve())

    def test_existing_tracked_evidence_can_be_baseline(self):
        first = self.run_snapshot()
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "add", "."], check=True)
        scope_dir = self.scope_dir()
        snapshots = [run / "snapshot.json" for run in scope_dir.glob("*-run-*")]
        self.assertEqual(len(snapshots), 1)
        original = snapshots[0].read_bytes()
        self.assertEqual(audit.verify_store(self.root, True), self.root.resolve())
        second = self.run_snapshot()
        self.assertEqual(second["comparison"]["baseline"], first["comparison"]["current"])
        self.assertEqual(snapshots[0].read_bytes(), original)

    def test_legacy_migration_preserves_baseline_and_evidence(self):
        first = self.run_snapshot()
        rule = self.data["ruleCollectionGroups"][0]["properties"]["ruleCollections"][0]["rules"][0]
        rule["destinationPorts"] = ["80"]
        second = self.run_snapshot()
        scope = self.scope_dir()
        legacy = self.root / ("scope-" + audit.scope_hash_for(SUB, GROUP))
        legacy.mkdir()
        before = {}
        for run in list(scope.iterdir()):
            token = audit.run_token(run.name)
            before[token] = {p.name: p.read_bytes() for p in run.iterdir()}
            run.rename(legacy / token)
        failed = legacy / ("run-" + uuid.uuid4().hex)
        failed.mkdir()
        (failed / "failed.json").write_text('{"status":"indeterminate"}', encoding="utf-8")
        with self.assertRaisesRegex(audit.AuditError, "migration_required"):
            self.run_snapshot()
        self.assertEqual(audit.migrate_legacy(self.root, SUB, GROUP), 3)
        self.assertEqual(audit.migrate_legacy(self.root, SUB, GROUP), 0)
        migrated = list(scope.iterdir())
        self.assertEqual(len(migrated), 3)
        for run in migrated:
            self.assertRegex(run.name, r"^\d{8}-\d{12}Z-run-[a-f0-9]{32}$")
            token = audit.run_token(run.name)
            if token in before:
                self.assertEqual({p.name: p.read_bytes() for p in run.iterdir()}, before[token])
        latest = self.run_snapshot()
        self.assertEqual(latest["status"], "no_changes")
        self.assertEqual(latest["comparison"]["baseline"], second["comparison"]["current"])
        self.assertNotEqual(first["comparison"]["current"], latest["comparison"]["baseline"])

    def test_migration_refuses_destination_collision_without_overwrite(self):
        self.run_snapshot()
        scope = self.scope_dir()
        run = next(scope.iterdir())
        token = audit.run_token(run.name)
        legacy = self.root / ("scope-" + audit.scope_hash_for(SUB, GROUP))
        legacy.mkdir()
        import shutil
        shutil.copytree(run, legacy / token)
        with self.assertRaisesRegex(audit.AuditError, "record_exists"):
            audit.migrate_legacy(self.root, SUB, GROUP)
        self.assertTrue((legacy / token / "snapshot.json").exists())
        self.assertTrue((run / "snapshot.json").exists())

    def test_same_minute_uses_distinct_run_directories(self):
        fixed = "2026-12-17T02:19:00.000000Z"
        with mock.patch.object(audit, "now", return_value=fixed):
            self.run_snapshot()
            second = self.run_snapshot()
        runs = list(self.scope_dir().glob("20261217-021900000000Z-run-*"))
        self.assertEqual(len(runs), 2)
        self.assertEqual(second["status"], "no_changes")

    def test_no_scope_in_errors(self):
        with mock.patch.dict("os.environ", {"AUDIT_SUBSCRIPTION_ID": "sensitive", "AUDIT_RESOURCE_GROUP": GROUP}):
            with mock.patch.object(sys, "argv", ["audit.py", "--approved"]):
                with mock.patch("builtins.print") as output:
                    self.assertEqual(audit.main(), 1)
                    self.assertNotIn("sensitive", output.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
