import unittest
from collections import deque

from PyQtApp.translation.translation_queue import pop_next_translation_request


class TranslationQueuePriorityTests(unittest.TestCase):
    def test_high_priority_precedes_older_low_priority_and_preserves_fifo(self):
        queue = deque([
            {"gumid": "low-1", "path_key": "INCOMING_LOW"},
            {"gumid": "high-1", "path_key": "INCOMING_HIGH"},
            {"gumid": "low-2", "path_key": "OUTGOING_LOW"},
            {"gumid": "high-2", "path_key": "OUTGOING_HIGH"},
        ])
        high = {"INCOMING_HIGH", "OUTGOING_HIGH"}

        self.assertEqual(pop_next_translation_request(queue, high)["gumid"], "high-1")
        self.assertEqual(pop_next_translation_request(queue, high)["gumid"], "high-2")
        self.assertEqual(pop_next_translation_request(queue, high)["gumid"], "low-1")
        self.assertEqual(pop_next_translation_request(queue, high)["gumid"], "low-2")
        self.assertEqual(len(queue), 0)

    def test_empty_queue_returns_none(self):
        self.assertIsNone(pop_next_translation_request(deque(), {"INCOMING_HIGH"}))

    def test_unknown_paths_remain_fifo_low_priority(self):
        queue = deque([
            {"gumid": "unknown-1", "path_key": "UNKNOWN"},
            {"gumid": "low-1", "path_key": "INCOMING_LOW"},
        ])
        self.assertEqual(
            pop_next_translation_request(queue, {"INCOMING_HIGH"})["gumid"],
            "unknown-1",
        )


if __name__ == "__main__":
    unittest.main()
