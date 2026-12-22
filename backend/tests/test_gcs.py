from hashlib import sha256
import os
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from google.api_core.exceptions import Forbidden, PreconditionFailed

from invoices.persistence.objects import GCSStore, StorageError, object_store
from invoices.services.originals import metadata


class GCSTests(TestCase):
    def setUp(self):
        self.data = b"%PDF-test"
        self.file = metadata("invoice.pdf", self.data, len(self.data), sha256(self.data).digest())
        self.file.tenant_id = uuid4()
        self.args = self.file.tenant_id, self.file.object_id
        self.bucket = Mock()
        self.blob = self.bucket.blob.return_value
        self.store = GCSStore(self.bucket)
        object_store.cache_clear()
        self.addCleanup(object_store.cache_clear)

    def test_private_create_and_cleanup(self):
        self.blob.generation = 44
        generation = self.store.put(*self.args, self.data)
        self.bucket.blob.assert_called_once_with(f"tenants/{self.args[0]}/originals/{self.args[1]}")
        self.assertEqual(self.blob.upload_from_string.call_args.kwargs["if_generation_match"], 0)
        self.store.delete(*self.args, generation=generation)
        self.assertEqual(self.blob.delete.call_args.kwargs["if_generation_match"], 44)

    def test_range_and_integrity(self):
        read = self.blob.download_as_bytes
        read.return_value = self.data
        self.assertEqual(self.store.read(self.file), self.data)
        self.assertEqual(read.call_args.kwargs["end"], len(self.data))
        for wrong in (b"x"*len(self.data), self.data + b"x"):
            read.return_value = wrong
            with self.assertRaisesRegex(StorageError, "integrity_failed"):
                self.store.read(self.file)

    def test_provider_errors_and_unguarded_delete(self):
        self.blob.upload_from_string.side_effect = PreconditionFailed("sensitive")
        with self.assertRaisesRegex(StorageError, "^write_failed$"):
            self.store.put(*self.args, self.data)
        self.blob.download_as_bytes.side_effect = Forbidden("sensitive")
        with self.assertRaisesRegex(StorageError, "^read_failed$"):
            self.store.read(self.file)
        with self.assertRaises(StorageError):
            self.store.delete(*self.args, generation=None)
        self.blob.delete.assert_not_called()

    @patch("invoices.persistence.objects.storage.Client")
    def test_configuration(self, client):
        with patch.dict(os.environ, {"INVOICE_GCS_BUCKET": "private"}, clear=True):
            self.assertIsInstance(object_store(), GCSStore)
            client.return_value.bucket.assert_called_once_with("private")
            object_store.cache_clear()
            os.environ["INVOICE_BUCKET"] = "s3"
            with self.assertRaises(StorageError):
                object_store()
