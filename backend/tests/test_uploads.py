from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from invoices.ingestion import Page
from invoices.openrouter import MODELS, complete_vision
from invoices.persistence.objects import StorageError
from invoices.persistence.repository import Claim, Replay
from invoices.services.uploads import save_upload
from test_pipeline import ANSWER, DATA, TEXT


class UploadTests(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = Path(folder) / "input"
        self.path.write_bytes(b"private")
        self.store = self.enterContext(patch("invoices.persistence.objects.object_store")).return_value
        self.repo = Mock()
        self.repo.scope.tenant_id = uuid4()
        self.repo.claim.return_value = Claim("key", uuid4())
        self.repo.complete.return_value = uuid4()
        self.text = Mock(return_value=(json.dumps(dict(DATA, vendor_name=None)), {"cost": 0}))
        self.vision = Mock(return_value=(ANSWER, {}))
        self.enterContext(patch("invoices.pipeline.ingest", return_value=[Page(TEXT, "pdf_text")]))
        self.render = self.enterContext(patch("invoices.pipeline.render", return_value=[b"jpg"]))

    def save(self):
        return save_upload(self.path, self.repo, "key", MODELS[0], self.text, self.vision, Mock(),
                           filename="private.pdf")

    def test_replay_never_invokes_model(self):
        self.repo.claim.return_value = Replay(uuid4())
        self.assertTrue(self.save().replayed)
        self.text.assert_not_called()
        self.repo.complete.assert_not_called()
        self.store.put.assert_not_called()

    def test_storage_failure_precedes_inference(self):
        self.store.put.side_effect = StorageError()
        with self.assertRaises(StorageError):
            self.save()
        self.text.assert_not_called()
        self.repo.fail.assert_called_once()
        self.store.delete.assert_not_called()

    def test_cleanup_only_removes_our_generation(self):
        self.store.put.return_value = 42
        self.repo.complete.side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            self.save()
        self.store.delete.assert_called_once_with(*self.store.put.call_args.args[:2], generation=42)

    def test_uncertain_commit_preserves_original(self):
        self.repo.complete.side_effect = RuntimeError()
        self.repo.fail.side_effect = PermissionError()
        with self.assertRaises(RuntimeError):
            self.save()
        self.store.delete.assert_not_called()

    def test_render_failure_does_not_invent_a_paid_call(self):
        self.render.side_effect = OSError()
        self.save()
        attempts = self.repo.complete.call_args.args[2]
        self.assertEqual(len(attempts), 1)
        self.assertEqual(attempts[0].outcome, "human_review")
        self.assertIn("render_failed", attempts[0].reason_codes)
        self.assertEqual(attempts[0].cost, Decimal("0"))
        self.vision.assert_not_called()

    def test_lower_score_keeps_both_snapshots(self):
        self.text.return_value = json.dumps(dict(DATA, line_items=[
            dict(DATA["line_items"][0], quantity=None)])), {}
        self.vision.return_value = json.dumps(dict(DATA, line_items=[
            dict(description="Other", quantity=None, unit_price=None, total=None)])), {}
        self.save()
        _, result, attempts = self.repo.complete.call_args.args
        text, vision = attempts
        self.assertEqual(text.scores_json, result["scores"])
        self.assertLess(vision.scores_json["overall"], text.scores_json["overall"])
        self.assertEqual(vision.outcome, "rejected")
        self.assertIn("score_regression", vision.reason_codes)
        self.assertIsNone(vision.cost)

    def test_truncated_vision_preserves_usage_without_candidate_score(self):
        response = {"usage": {"cost": 0.00041, "completion_tokens": 12},
                    "choices": [{"message": {"content": "private"}, "finish_reason": "length"}]}
        self.vision.side_effect = lambda images: complete_vision(images, MODELS[0], "fake")
        with patch("invoices.openrouter.request", return_value=response):
            self.save()
        vision = self.repo.complete.call_args.args[2][-1]
        self.assertIsNone(vision.scores_json)
        self.assertEqual(vision.cost, Decimal("0.00041"))
        self.assertEqual(vision.output_tokens, 12)
        self.assertEqual(vision.reason_codes, ("incomplete_output",))
        self.assertNotIn("private", repr(vision))
