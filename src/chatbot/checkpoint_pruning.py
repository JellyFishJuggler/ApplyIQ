from collections.abc import Sequence
from typing import Any


CHECKPOINTS_TO_RETAIN_QUERY = """
    SELECT checkpoint_id, checkpoint_ns
    FROM checkpoints
    WHERE thread_id = %s
    ORDER BY checkpoint_id DESC
    LIMIT %s
"""


def build_prune_delete_queries(
    thread_id: str,
    retained_ids: Sequence[Any],
    retained_namespaces: Sequence[str],
) -> list[tuple[str, str, tuple[Any, ...]]]:
    if not retained_ids:
        return []

    queries = [
        (
            "writes_deleted",
            """
            DELETE FROM checkpoint_writes
            WHERE thread_id = %s AND NOT (checkpoint_id = ANY(%s))
            """,
            (thread_id, list(retained_ids)),
        )
    ]

    if retained_namespaces:
        queries.append(
            (
                "blobs_deleted",
                """
                DELETE FROM checkpoint_blobs
                WHERE thread_id = %s
                AND (
                    NOT (COALESCE(checkpoint_ns, '') = ANY(%s))
                    OR (
                        EXISTS (
                            SELECT 1
                            FROM checkpoint_writes rw
                            WHERE rw.thread_id = %s
                            AND rw.checkpoint_id = ANY(%s)
                        )
                        AND NOT EXISTS (
                            SELECT 1
                            FROM checkpoint_writes rw
                            WHERE rw.thread_id = checkpoint_blobs.thread_id
                            AND rw.checkpoint_ns = checkpoint_blobs.checkpoint_ns
                            AND rw.channel = checkpoint_blobs.channel
                            AND rw.checkpoint_id = ANY(%s)
                        )
                    )
                )
                """,
                (
                    thread_id,
                    list(retained_namespaces),
                    thread_id,
                    list(retained_ids),
                    list(retained_ids),
                ),
            )
        )

    queries.append(
        (
            "checkpoints_deleted",
            """
            DELETE FROM checkpoints
            WHERE thread_id = %s AND NOT (checkpoint_id = ANY(%s))
            """,
            (thread_id, list(retained_ids)),
        )
    )
    return queries
