import re
import unittest

from src.chatbot.checkpoint_pruning import (
    CHECKPOINTS_TO_RETAIN_QUERY,
    build_prune_delete_queries,
)


class CheckpointPruningQueryTests(unittest.TestCase):
    def test_every_pruning_query_has_matching_placeholder_and_parameter_counts(self):
        queries = [
            (
                "select_retained",
                CHECKPOINTS_TO_RETAIN_QUERY,
                ("thread-1", 2),
            ),
            *build_prune_delete_queries(
                "thread-1",
                ["checkpoint-1", "checkpoint-2"],
                ["", "nested"],
            ),
        ]

        for name, query, params in queries:
            with self.subTest(query=name):
                self.assertEqual(len(re.findall(r"(?<!%)%s", query)), len(params))

    def test_empty_retained_ids_never_build_delete_queries(self):
        self.assertEqual(build_prune_delete_queries("thread-1", [], [""]), [])

    def test_empty_namespaces_skip_blob_delete_but_keep_other_pruning(self):
        queries = build_prune_delete_queries(
            "thread-1",
            ["checkpoint-1"],
            [],
        )

        self.assertEqual(
            [name for name, _, _ in queries],
            ["writes_deleted", "checkpoints_deleted"],
        )
        for _, query, params in queries:
            self.assertEqual(len(re.findall(r"(?<!%)%s", query)), len(params))


if __name__ == "__main__":
    unittest.main()
