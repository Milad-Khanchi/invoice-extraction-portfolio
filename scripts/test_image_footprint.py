import json
import unittest
from unittest.mock import Mock

from image_footprint import footprint


def descriptor(number, size):
    return {"digest": f"sha256:{number:064x}", "size": size}


class FootprintTests(unittest.TestCase):
    def test_index_counts_shared_layer_once(self):
        index = {"manifests": [descriptor(2, 100), descriptor(3, 150)]}
        raw = json.dumps(index).encode()
        fetch = Mock(side_effect=[raw] + [
            json.dumps({"config": descriptor(i, 20), "layers": [descriptor(6, 300)]})
            for i in (4, 5)
        ])
        blobs = footprint("example@" + descriptor(1, 1)["digest"], fetch)
        self.assertEqual(sum(blobs.values()), len(raw) + 590)
        self.assertEqual(fetch.call_count, 3)

    def test_mutable_tag_rejected_before_fetch(self):
        fetch = Mock()
        with self.assertRaises(ValueError):
            footprint("example:latest", fetch)
        fetch.assert_not_called()

    def test_missing_layer_size_fails(self):
        raw = json.dumps({"config": descriptor(2, 5), "layers": [{}]})
        with self.assertRaises(KeyError):
            footprint("example@" + descriptor(1, 1)["digest"], lambda _: raw)
