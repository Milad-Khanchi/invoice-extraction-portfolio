from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

from PIL import Image

from invoices.api.history import detail, original_file
from invoices.api.service import Failure
from invoices.persistence.objects import LocalStore, ObjectStore, StorageError
from invoices.services.originals import metadata, preview


class OriginalTests(TestCase):
    def setUp(self):
        self.data = b"%PDF-test"
        self.file = metadata("../private\r\n.pdf", self.data, len(self.data), sha256(self.data).digest())
        self.file.tenant_id = uuid4()

    def test_private_local_round_trip_and_integrity(self):
        store = LocalStore(Path(self.enterContext(TemporaryDirectory())) / "originals")
        args = self.file.tenant_id, self.file.object_id
        store.put(*args, self.data)
        self.assertEqual(store.read(self.file), self.data)
        self.assertEqual(self.file.filename, "private.pdf")
        path = store.path(*args)
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        path.write_bytes(self.data + b"extra")
        with self.assertRaises(StorageError):
            store.read(self.file)
        store.delete(*args)
        self.assertFalse(path.exists())

    def test_s3_key_and_verification(self):
        client = Mock()
        store = ObjectStore(client, "test")
        args = self.file.tenant_id, self.file.object_id
        store.put(*args, self.data)
        key = f"tenants/{args[0]}/originals/{args[1]}"
        self.assertEqual(client.put_object.call_args.kwargs["Key"], key)
        client.get_object.return_value = {"Body": BytesIO(self.data)}
        self.assertEqual(store.read(self.file), self.data)
        client.get_object.assert_called_once_with(Bucket="test", Key=key)
        client.get_object.return_value = {"Body": BytesIO(b"wrongdata")}
        with self.assertRaises(StorageError):
            store.read(self.file)
        store.delete(*args)
        client.delete_object.assert_called_once_with(Bucket="test", Key=key)

    def test_old_invoice_still_has_extraction(self):
        repo = Mock()
        repo.original.return_value = None
        repo.attempts.return_value = []
        invoice_id = uuid4()
        response = detail(invoice_id, repo)
        self.assertIsNone(response["original"])
        self.assertEqual(response["extraction"], repo.get.return_value.extraction_json)
        with self.assertRaises(Failure) as error:
            original_file(invoice_id, repository=repo)
        self.assertEqual(error.exception.status, 404)

    def test_image_previews_are_bounded(self):
        for fmt in ("PNG", "JPEG"):
            output = BytesIO()
            Image.new("RGB", (2000, 400)).save(output, format=fmt)
            data = output.getvalue()
            media = "image/" + fmt.lower()
            image, count = preview(data, media, 1)
            self.assertEqual(count, 1)
            with Image.open(BytesIO(image)) as result:
                self.assertEqual((result.format, result.size), ("PNG", (1500, 300)))
            with self.assertRaises(ValueError):
                preview(data, media, 2)
