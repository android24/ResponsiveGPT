"""Fail-closed audit tests: alter only in-memory views of sealed evidence."""
import json
import unittest
from unittest.mock import patch

from scripts import review_g6_question_coordinate_fixture as review


class NegativeEvidence(unittest.TestCase):
    def changed_rows(self, database, query, mutate):
        original = review.rows
        def read(path, sql):
            data = original(path,sql)
            if path.name == database and sql == query:
                data = [dict(r) for r in data]
                mutate(data)
            return data
        return patch.object(review, "rows", read)

    def test_generated_but_undelivered_is_not_success(self):
        def remove_ack(data):
            row, = [r for r in data if r["feedback_id"].startswith("P2:")]
            row["result"] = json.dumps({"status":"withheld_frozen_evaluation"})
        with self.changed_rows("scores.sqlite","SELECT * FROM deliveries",remove_ack):
            with self.assertRaisesRegex(ValueError,"not delivered to learner"):
                review.review_arm("speed")

    def test_extra_version_cannot_be_hidden_by_held_result(self):
        def extra(data):
            data.append({**data[0],"version":1})
        with self.changed_rows("preferences.sqlite","SELECT * FROM versions",extra):
            with self.assertRaisesRegex(ValueError,"cross-coordinate permission"):
                review.review_arm("speed")

    def test_frozen_reply_cannot_be_treated_as_delivered(self):
        def wrong(data):
            row, = [r for r in data if r["feedback_id"]=="P1:episode:2:frame:600"]
            row["result"] = json.dumps({"status":"queued"})
        with self.changed_rows("scores.sqlite","SELECT * FROM deliveries",wrong):
            with self.assertRaisesRegex(ValueError,"frozen receipt ingested"):
                review.review_arm("native")


if __name__ == "__main__":
    unittest.main()
