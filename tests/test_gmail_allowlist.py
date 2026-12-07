import unittest

from src.chatbot.api import (
    _gmail_sender_is_sent_recipient,
    _gmail_target_terms,
)
from src.chatbot.llm.tools import JobApplication


class GmailAllowlistTests(unittest.TestCase):
    def test_sent_recipient_match_is_exact_not_substring(self):
        self.assertTrue(
            _gmail_sender_is_sent_recipient(
                "Recruiter <recruiter@acme.com>",
                {"recruiter@acme.com"},
            )
        )
        self.assertFalse(
            _gmail_sender_is_sent_recipient(
                "Fake <fake-recruiter@acme.com>",
                {"recruiter@acme.com"},
            )
        )

    def test_target_terms_include_company_and_existing_domains(self):
        application = JobApplication(
            user_id="alice",
            company="Acme Labs",
            role="Engineer",
            status="Applied",
            contact_referral="Jane <jane@careers.acme.com>",
            job_link="https://jobs.acme.com/123",
            updated_at="2026-12-07",
        )

        companies, targets = _gmail_target_terms([application])

        self.assertIn("Acme Labs", companies)
        self.assertIn("jane@careers.acme.com", targets)
        self.assertIn("careers.acme.com", targets)
        self.assertIn("jobs.acme.com", targets)


if __name__ == "__main__":
    unittest.main()
