import unittest

from data_sync_tool import compute_diff
from data_sync_tool.models import dataset_hash, record_hash


class ComputeDiffTests(unittest.TestCase):
    def test_added_updated_deleted_unchanged(self):
        source = [
            {"id": "1", "name": "Alice"},
            {"id": "2", "name": "Bob", "city": "Shanghai"},
            {"id": "3", "name": "Carol"},
        ]
        target = [
            {"id": "1", "name": "Alice"},
            {"id": "2", "name": "Bob", "city": "Nanjing"},
            {"id": "4", "name": "Dave"},
        ]
        diff = compute_diff(source, target)
        self.assertEqual(diff.added_pks, ["3"])
        self.assertEqual(diff.updated_pks, ["2"])
        self.assertEqual(diff.deleted_pks, ["4"])
        self.assertEqual(diff.unchanged_pks, ["1"])
        self.assertEqual(diff.updated[0].source["city"], "Shanghai")
        self.assertEqual(diff.updated[0].target["city"], "Nanjing")

    def test_key_order_and_value_types_do_not_count_as_update(self):
        source = [{"id": 1, "qty": 2, "flag": True}]
        target = [{"flag": "true", "qty": "2", "id": "1"}]
        diff = compute_diff(source, target)
        self.assertEqual(diff.unchanged_pks, ["1"])
        self.assertEqual(diff.updated_pks, [])

    def test_custom_primary_key(self):
        source = [{"sku": "a-1", "price": 10}]
        target = [{"sku": "a-1", "price": 9}]
        diff = compute_diff(source, target, pk_field="sku")
        self.assertEqual(diff.updated_pks, ["a-1"])

    def test_empty_datasets(self):
        diff = compute_diff([], [])
        self.assertEqual(diff.added_pks, [])
        self.assertEqual(diff.deleted_pks, [])
        diff = compute_diff([{"id": "1"}], [])
        self.assertEqual(diff.added_pks, ["1"])
        diff = compute_diff([], [{"id": "1"}])
        self.assertEqual(diff.deleted_pks, ["1"])

    def test_duplicate_primary_key_raises(self):
        with self.assertRaises(ValueError):
            compute_diff([{"id": "1"}, {"id": "1"}], [])
        with self.assertRaises(ValueError):
            compute_diff([], [{"id": "1"}, {"id": "1"}])

    def test_missing_or_empty_primary_key_raises(self):
        with self.assertRaises(ValueError):
            compute_diff([{"name": "no id"}], [])
        with self.assertRaises(ValueError):
            compute_diff([{"id": ""}], [])

    def test_hashes_are_stable_and_content_sensitive(self):
        self.assertEqual(
            record_hash({"id": "1", "a": 1}), record_hash({"a": "1", "id": "1"})
        )
        self.assertNotEqual(
            record_hash({"id": "1", "a": 1}), record_hash({"id": "1", "a": 2})
        )
        self.assertEqual(
            dataset_hash([{"id": "2"}, {"id": "1"}]),
            dataset_hash([{"id": "1"}, {"id": "2"}]),
        )


if __name__ == "__main__":
    unittest.main()
