#!/usr/bin/env python3
"""Switchable centers catalog flag (SY Centers default)."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from api.centers_backend import (  # noqa: E402
    BACKEND_SAHAJA_ATLAS,
    BACKEND_SYCENTERS,
    get_backend,
    resolve_backend_name,
)


class CentersBackendFlagTests(unittest.TestCase):
    def test_default_is_sycenters(self):
        os.environ.pop("CENTERS_BACKEND", None)
        self.assertEqual(resolve_backend_name(), BACKEND_SYCENTERS)
        self.assertEqual(get_backend().name, BACKEND_SYCENTERS)

    def test_atlas_aliases(self):
        self.assertEqual(resolve_backend_name("sahaja_atlas"), BACKEND_SAHAJA_ATLAS)
        self.assertEqual(resolve_backend_name("sahaja-atlas"), BACKEND_SAHAJA_ATLAS)
        self.assertEqual(resolve_backend_name("atlas"), BACKEND_SAHAJA_ATLAS)

    def test_unknown_backend_rejected(self):
        with self.assertRaises(ValueError):
            resolve_backend_name("other")

    def test_atlas_backend_selected_without_changing_default(self):
        os.environ.pop("CENTERS_BACKEND", None)
        self.assertEqual(get_backend().name, BACKEND_SYCENTERS)
        self.assertEqual(get_backend("sahaja_atlas").name, BACKEND_SAHAJA_ATLAS)
        self.assertEqual(get_backend().name, BACKEND_SYCENTERS)


if __name__ == "__main__":
    unittest.main()
