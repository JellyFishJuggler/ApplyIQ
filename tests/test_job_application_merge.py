import unittest
from types import SimpleNamespace

from src.chatbot.job_application_merge import (
    application_matches_delete_filters,
    companies_match,
    merge_job_notes,
    normalize_company_name,
    should_update_gmail_status,
)


class JobApplicationMergeTests(unittest.TestCase):
    def test_application_delete_filters_combine_status_and_inclusive_date_range(self):
        application = SimpleNamespace(
            company="Acme",
            role="Backend Engineer",
            role_track="Software",
            status="Interview",
            source="LinkedIn",
            date_applied="2026-03-15",
            updated_at="2026-04-02 12:30",
        )
        filters = {
            "company": "Acme Labs",
            "role": "backend engineer",
            "role_track": "software",
            "status": "interview",
            "source": "linkedin",
            "applied_date_from": "2026-03-15",
            "applied_date_to": "2026-03-20",
        }

        self.assertTrue(
            application_matches_delete_filters(
                company=application.company,
                role=application.role,
                role_track=application.role_track,
                status=application.status,
                source=application.source,
                date_applied=application.date_applied,
                updated_at=application.updated_at,
                filters=filters,
            )
        )
        self.assertFalse(
            application_matches_delete_filters(
                company=application.company,
                role=application.role,
                role_track=application.role_track,
                status=application.status,
                source=application.source,
                date_applied=application.date_applied,
                updated_at=application.updated_at,
                filters={**filters, "status": "rejected"},
            )
        )

    def test_updated_date_filter_excludes_rows_outside_inclusive_range(self):
        self.assertFalse(
            application_matches_delete_filters(
                company="Acme",
                role="Engineer",
                role_track="Software",
                status="Interview",
                source="LinkedIn",
                date_applied="2026-03-15",
                updated_at="2026-04-03 12:30",
                filters={
                    "updated_date_from": "2026-04-01",
                    "updated_date_to": "2026-04-02",
                },
            )
        )

    def test_company_normalization_removes_repeated_suffixes(self):
        self.assertEqual(
            normalize_company_name("  Intact India Pvt. Ltd.  "),
            "intact",
        )

    def test_company_matching_allows_containment_and_rejects_short_fragments(self):
        self.assertTrue(companies_match("Intact", "Intact India"))
        self.assertTrue(companies_match("Acme Labs", "Acme"))
        self.assertFalse(companies_match("abc", "abcdef"))
        self.assertFalse(companies_match("Acme", "Globex"))

    def test_gmail_status_only_moves_forward_or_keeps_equal_rank(self):
        self.assertFalse(should_update_gmail_status("Interview", "Applied"))
        self.assertTrue(should_update_gmail_status("Rejected", "Offer"))
        self.assertTrue(should_update_gmail_status("Applied", "Assessment"))
        self.assertTrue(should_update_gmail_status("Interview", "Rejected"))
        self.assertTrue(should_update_gmail_status("Applied", "Applied"))

    def test_gmail_notes_append_without_erasing_or_duplicating_existing_notes(self):
        merged = merge_job_notes(
            "Applied via referral",
            "Interview scheduled",
            from_gmail=True,
        )
        self.assertEqual(
            merged,
            "Applied via referral\n\n[Gmail] Interview scheduled",
        )
        self.assertEqual(
            merge_job_notes(merged, "Interview scheduled", from_gmail=True),
            merged,
        )
        self.assertEqual(
            merge_job_notes(merged, "", from_gmail=True),
            merged,
        )


if __name__ == "__main__":
    unittest.main()
