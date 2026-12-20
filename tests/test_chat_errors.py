import unittest
from contextlib import redirect_stderr
from io import StringIO

from src.chatbot.chat_errors import build_chat_error_payload, classify_chat_error


class ChatErrorTests(unittest.TestCase):
    def test_errors_are_classified_into_safe_categories(self):
        self.assertEqual(
            classify_chat_error(RuntimeError("429 quota exceeded")),
            "rate_limit",
        )
        self.assertEqual(
            classify_chat_error(TimeoutError("deadline exceeded")),
            "timeout",
        )
        self.assertEqual(
            classify_chat_error(ValueError("400 INVALID_ARGUMENT bad history")),
            "invalid_conversation",
        )
        self.assertEqual(
            classify_chat_error(ConnectionError("database connection lost")),
            "database",
        )

    def test_payload_is_safe_while_stderr_has_trace_and_correlation_details(self):
        exc = RuntimeError("SQL password=do-not-send")
        try:
            raise exc
        except RuntimeError as caught:
            with redirect_stderr(StringIO()) as stderr:
                payload = build_chat_error_payload(caught, "thread-123")

        self.assertEqual(
            set(payload),
            {"type", "error_id", "error_code", "error_message"},
        )
        self.assertEqual(payload["error_code"], "generation_failed")
        self.assertNotIn("SQL", payload["error_message"])
        self.assertEqual(len(payload["error_id"]), 8)
        self.assertIn(f"error_id={payload['error_id']}", stderr.getvalue())
        self.assertIn("thread_id=thread-123", stderr.getvalue())
        self.assertIn("RuntimeError", stderr.getvalue())
        self.assertIn("SQL password=do-not-send", stderr.getvalue())
        self.assertIn("Traceback", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
