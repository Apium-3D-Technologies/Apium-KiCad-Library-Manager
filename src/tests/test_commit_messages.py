"""Generated messages keep one application prefix and one final signature."""
import unittest

from apium_lib.commit_messages import FOOTER, format_commit_message


class CommitMessageTests(unittest.TestCase):
    def test_operation_categories_use_one_application_prefix(self):
        for subject in ("feat: Add logo", "fix: Add logo", "chore: Add logo", "aklm: Add logo", "Add logo"):
            message = format_commit_message(subject)
            self.assertEqual(message, "aklm: Add logo\n\n" + FOOTER)

    def test_existing_body_and_recovery_identity_survive_replay(self):
        original = "fix(pins): Rename pin\n\nKeep the user explanation.\n\nApium-Operation: old-id"
        result = format_commit_message(original)
        self.assertTrue(result.startswith("aklm: Rename pin\n\nKeep the user explanation."))
        self.assertIn("Apium-Operation: old-id", result)
        self.assertEqual(format_commit_message(result), result)

    def test_signature_and_operation_marker_are_not_duplicated(self):
        result = format_commit_message("feat: Add logo", ["Update logo files"], "operation-id")
        repeated = format_commit_message(result, operation_id="operation-id")
        self.assertEqual(repeated, result)
        self.assertEqual(repeated.count(FOOTER), 1)
        self.assertEqual(repeated.count("Apium-Operation: operation-id"), 1)
        self.assertEqual(repeated.splitlines()[-1], FOOTER)

    def test_change_details_remain_wrapped_and_credentials_redacted(self):
        result = format_commit_message("fix: Update properties", ["A long property value " * 10,
                                       "URL https://user:secret@example.com/repo", "password=secret"], "identity")
        self.assertNotIn("secret", result)
        self.assertTrue(all(len(line) <= 72 for line in result.splitlines()))
        self.assertTrue(result.endswith("\n" + FOOTER))

    def test_empty_subjects_and_invalid_identities_are_rejected(self):
        for subject in ("", "\n\r\n", "feat: ", "fix: bad\0subject"):
            with self.assertRaises(ValueError):
                format_commit_message(subject)
        with self.assertRaises(ValueError):
            format_commit_message("fix: Update", operation_id="bad\nidentity")
