"""Regression tests for the Cantell IATA working data adapter."""
import unittest

from server import checked_iata_68, normalize_working_iata_catalog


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

    def test_68_does_not_inherit_67_guesses(self):
        with self.assertRaises(ValueError):
            checked_iata_68(working_catalog(acetal()))
        catalog = normalize_working_iata_catalog({
            "version": "IATA DGR 68th Edition (2027)", "schemaVersion": "1.0",
            "records": [acetal(icao2023_2024Baseline={"properShippingName":"Acetal*",
                                "classDivision":"3","packingGroup":"II"})],
        })
        entry, = checked_iata_68(catalog)["entries"]
        self.assertFalse(entry["technicalRequired"])
        self.assertTrue(entry["blocked"])
        self.assertEqual(entry["options"], [])

    def test_68_verification_and_phased_out_names(self):
        row = working_catalog(acetal())["entries"][0]
        def checked(**fields):
            return checked_iata_68({"edition":"68","verifiedAgainstDgr":True,
                                    "entries":[{**row, **fields}]})["entries"][0]
        self.assertTrue(checked()["blocked"])
        self.assertTrue(checked(verifiedAgainstDgr=True,specialProvisions="A3 A808")["blocked"])
        self.assertFalse(checked(verifiedAgainstDgr=True).get("blocked"))
        for number in ("UN 3561","UN 3562"):
            self.assertTrue(checked(number=number,verifiedAgainstDgr=True)["technicalRequired"])
