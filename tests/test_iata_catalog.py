"""Regression tests for the Cantell IATA working data adapter."""
import unittest
import datetime
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
import server

from server import normalize_working_iata_catalog


def working_catalog(*records):
    return normalize_working_iata_catalog({
        "version": "IATA DGR 67th Edition (2026) - Cantell working regulatory dataset",
        "schemaVersion": "1.0", "records": records,
    })


def acetal(**overrides):
    return {
        "unId": "UN1088", "iataProperShippingName": "Acetal",
        "properShippingName": "Acetal", "classDivision": "3", "packingGroup": "II",
        "includeInRegulatoryList": True,
        "limitedQuantityPackingInstruction": "Y341", "limitedQuantityMaxNetQuantityPerPackage": "1 L",
        "passengerCargoPackingInstruction": "353", "passengerCargoMaxNetQuantityPerPackage": "5 L",
        "cargoOnlyPackingInstruction": "364", "cargoOnlyMaxNetQuantityPerPackage": "60 L",
        "ups": {"tableFields": {"cargoOnlyMaxNetQuantityPerPackage": "30 L"}},
        **overrides,
    }


class IataCatalogTest(unittest.TestCase):
    def test_acetal_uses_regulatory_values_and_marks_unverified(self):
        catalog = working_catalog(acetal())
        self.assertEqual(catalog["edition"], "67")
        self.assertFalse(catalog["verifiedAgainstDgr"])
        row, = catalog["entries"]
        self.assertEqual((row["id"], row["number"], row["group"]), ("1088-acetal", "UN 1088", "II"))
        self.assertEqual(row["options"], [["lq", "Y341", 1, "L"], ["pax", "353", 5, "L"], ["cao", "364", 60, "L"]])
        self.assertFalse(row["technicalRequired"])
        self.assertFalse(row["verifiedAgainstDgr"])

    def test_technical_marker_is_tied_to_the_variant(self):
        historical = {"properShippingName": "Flammable liquid, n.o.s.*",
                      "classDivision": "3", "packingGroup": "I II III"}
        base = acetal(unId="UN1993", iataProperShippingName="Flammable liquid, n.o.s.",
                      properShippingName="Flammable liquid, n.o.s.", icao2023_2024Baseline=historical)
        row, other_class = working_catalog(base, {**base, "classDivision": "4.1"})["entries"]
        self.assertTrue(row["technicalRequired"])
        self.assertFalse(other_class["technicalRequired"])
        explicit, = working_catalog({**base, "technicalRequired": False})["entries"]
        self.assertFalse(explicit["technicalRequired"])

    def test_unknown_limits_do_not_enable_a_packing_instruction(self):
        row, = working_catalog(acetal(
            limitedQuantityMaxNetQuantityPerPackage=None,
            passengerCargoPackingInstruction="Forbidden",
            cargoOnlyMaxNetQuantityPerPackage="50 mL or 50 g",
        ))["entries"]
        self.assertEqual(row["options"], [["cao", "364", None, "", "50 mL or 50 g", {"L": .05, "kg": .05}]])

    def test_battery_references_require_the_right_number_and_section(self):
        for number, name, pi, limit in (("3480", "Lithium ion batteries", "965", 10),
                                        ("3090", "Lithium metal batteries", "968", 2.5)):
            source = {"unId": "UN" + number, "iataProperShippingName": name, "classDivision": "9",
                      "includeInRegulatoryList": True, "passengerCargoPackingInstruction": "Forbidden",
                      "cargoOnlyPackingInstruction": "See " + pi}
            entry, = working_catalog(source)["entries"]
            self.assertEqual(entry["options"], [["cao-ia", pi, 35, "kg"], ["cao-ib", pi + " IB", limit, "kg"]])
            for invalid in ({"unId": "UN3481"}, {"cargoOnlyPackingInstruction": "Forbidden"},
                            {"cargoOnlyPackingInstruction": "See Part 1;6"}):
                self.assertEqual(working_catalog({**source, **invalid})["entries"][0]["options"], [])

    def test_excludes_operator_only_rows_and_requires_consistent_edition(self):
        self.assertEqual(working_catalog(acetal(includeInRegulatoryList=False))["entries"], [])
        with self.assertRaises(ValueError):
            normalize_working_iata_catalog({
                "version": "IATA DGR 68th Edition (2026)", "schemaVersion": "1.0", "records": [],
            })

class DualIataCatalogTest(unittest.TestCase):
    def setUp(self):
        server.iata_catalog.cache_clear()
        server.iata_catalogs.cache_clear()
        self.addCleanup(server.iata_catalog.cache_clear)
        self.addCleanup(server.iata_catalogs.cache_clear)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "68.json"

    def test_calendar_boundary_and_nonverified_catalog(self):
        fixture = {"edition": "68", "verifiedAgainstDgr": False, "catalogStatus": "Synthetic test",
                   "entries": [{"id": "1088-acetal", "number": "UN 1088", "name": "Acetal",
                                "hazard": "3", "group": "II", "options": [["pax", "353", 4, "L"]]}]}
        self.path.write_text(json.dumps(fixture))
        with patch.dict(os.environ, {"CANTELL_IATA_CATALOG": "", "CANTELL_IATA_CATALOG_68": str(self.path)}):
            catalogs = server.iata_catalogs()
            self.assertEqual(set(catalogs), {"67","68"})
            self.assertEqual(catalogs["67"]["entries"][0]["options"][1][2], 5)
            self.assertEqual(catalogs["68"]["entries"][0]["options"][0][2], 4)
            self.assertFalse(catalogs["68"]["verifiedAgainstDgr"])
            utc = datetime.timezone.utc
            self.assertEqual(server.lookup_iata_catalog(datetime.datetime(2026,12,31,22,59,tzinfo=utc))["edition"], "67")
            self.assertEqual(server.lookup_iata_catalog(datetime.datetime(2026,12,31,23,0,tzinfo=utc))["edition"], "68")

    def test_missing_68_does_not_relabel_67(self):
        with patch.dict(os.environ, {"CANTELL_IATA_CATALOG": "", "CANTELL_IATA_CATALOG_68": ""}):
            self.assertEqual(server.lookup_iata_catalog(datetime.datetime(2027,1,1,tzinfo=datetime.timezone.utc))["edition"], "67")

    def test_rejects_forbidden_with_options_and_duplicate_ids(self):
        base = {"id":"test", "options":[["pax","123",1,"kg"]], "allForbidden":True}
        for entries in [[base], [{**base,"allForbidden":False},{**base,"allForbidden":False}]]:
            server.iata_catalogs.cache_clear()
            self.path.write_text(json.dumps({"edition":"68","entries":entries}))
            with patch.dict(os.environ, {"CANTELL_IATA_CATALOG":"", "CANTELL_IATA_CATALOG_68":str(self.path)}):
                with self.assertRaises(ValueError): server.iata_catalogs()
