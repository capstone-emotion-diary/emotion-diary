import unittest

from scripts.run_android_validation import instrumentation_passed


class AndroidValidationTest(unittest.TestCase):
    def test_requires_expected_tests_and_rejects_adb_success_with_test_failure(self):
        self.assertTrue(instrumentation_passed("Time: 1.2\n\nOK (4 tests)\n", 4))
        self.assertTrue(instrumentation_passed("OK (1 test)\n", 1))
        for output in (
            "OK (0 tests)",
            "OK (1 test)",
            "INSTRUMENTATION_RESULT: shortMsg=Process crashed.",
            "FAILURES!!!\nTests run: 4, Failures: 1",
            "OK (4 tests)\nINSTRUMENTATION_FAILED: runner failed",
        ):
            self.assertFalse(instrumentation_passed(output, 4), output)
