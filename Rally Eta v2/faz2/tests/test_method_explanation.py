"""The explanation read to the steward must match the time on the screen."""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from src.baseline.live_baseline import calculate_live_baseline
from src.prediction.live_rally import calculate_rally_tables
from src.prediction.method_explanation import explain_baseline, explain_methods, short_rally_name

URL = "https://sonuc.tosfed.org.tr/yaris/171/"
NAMES = ("Ali", "Bora", "Cem", "Deniz")


def rally(*stages):
    """Each stage lists the times of Ali, Bora, Cem and Deniz; None = no result."""
    return {
        "rally_id": 171, "rally_name": "Test Rallisi", "surface": "gravel", "suggested_stage": len(stages),
        "stages": [
            {"stage_number": number, "stage_name": f"ÖE{number} - {name}", "stage_length_km": km,
             "results": [{"driver_name": driver, "car_number": str(index), "car_class": "3", "time_str": value}
                         for index, (driver, value) in enumerate(zip(NAMES, times), 1) if value]}
            for number, (name, km, times) in enumerate(stages, 1)
        ],
    }


def example():
    return rally(
        ("Orman - 1", 10.0, ("10:12:0", "10:00:0", "10:30:0", "10:40:0")),
        ("Sahil - 1", 20.0, ("20:24:0", "20:00:0", "21:00:0", "21:20:0")),
        ("Orman - 2", 10.0, (None, "09:50:0", "10:19:5", "10:29:3")),
    )


def explained(data, driver, stage, **kwargs):
    details = {}
    rows = calculate_rally_tables(data, details=details, **kwargs)[stage]
    row = next(item for item in rows if item["Pilot"] == driver)
    return row, {item.method: item for item in explain_methods(driver, stage, **details[stage, driver])}


class MethodExplanationTests(unittest.TestCase):
    def test_every_method_states_the_time_shown_in_the_table(self):
        row, items = explained(example(), "Ali", 3)
        self.assertEqual(list(items), ["Km Bazlı", "Yüzde Bazlı", "Saha Bazlı", "Aynı Parkur"])
        for method, item in items.items():
            with self.subTest(method=method):
                self.assertEqual(item.text.splitlines()[0], f"Ali · SS3 · {method}: {row[method]}")
                self.assertTrue(all(rows for _title, rows in item.tables))

    def test_percentage_names_the_times_and_the_holder_of_the_class_best(self):
        _, items = explained(example(), "Ali", 3)
        text, table = items["Yüzde Bazlı"].text, items["Yüzde Bazlı"].tables[0][1]
        self.assertIn("pilotun SS1 ve SS2 dereceleri", text)
        self.assertIn("ortalama oranı 1,0200", text)
        self.assertIn("Rally3 sınıfının SS3 en iyi derecesi 09:50:000 (Bora)", text)
        self.assertEqual([line["Pilotun derecesi"] for line in table], ["10:12:0", "20:24:0"])
        self.assertEqual(table[0]["Sınıf en iyisi"], "10:00:0 (Bora)")

    def test_outlier_and_missing_stages_are_named(self):
        stages = [("Etap", 10.0, ("10:12:0", "10:00:0", "10:30:0", None)) for _ in range(5)]
        stages[2] = ("Etap", 10.0, ("14:00:0", "10:00:0", "10:30:0", None))
        stages[3] = ("Etap", 10.0, (None, "10:00:0", "10:30:0", None))
        stages.append(("Etap", 10.0, (None, "10:00:0", "10:30:0", None)))
        data = rally(*stages)
        data["stages"][3]["results"].append(
            {"driver_name": "Ali", "car_number": "1", "car_class": "3", "time_str": "15:00:0", "status": "SUPER_RALLY"})
        _, items = explained(data, "Ali", 6)
        text = items["Yüzde Bazlı"].text
        self.assertIn("pilotun SS1, SS2 ve SS5 dereceleri", text)
        self.assertIn("SS3 hesaba katılmadı", text)
        self.assertIn("kullanılmayan: SS4.", text)
        status = {line["Etap"][:3]: line["Durum"] for line in items["Yüzde Bazlı"].tables[0][1]}
        self.assertEqual(status["SS3"], "Elendi (normalinden sapma)")
        self.assertNotIn("SS4", [line["Etap"] for line in items["Saha Bazlı"].tables[1][1]])

    def test_field_tables_carry_the_whole_calculation(self):
        _, items = explained(example(), "Ali", 3)
        (_, rivals), (_, transfers) = items["Saha Bazlı"].tables
        self.assertEqual({line["Rakip"] for line in rivals}, {"Bora", "Cem", "Deniz"})
        self.assertEqual([line["Etap"] for line in transfers], ["SS1", "SS2"])
        # The other pass of the same course counts three times.
        self.assertEqual([line["Ağırlık"] for line in transfers], ["%75,0", "%25,0"])
        percent = [float(line["Ağırlık"][1:].replace(",", ".")) for line in rivals]
        self.assertAlmostEqual(sum(percent), 100, delta=0.2)
        self.assertEqual(percent, sorted(percent, reverse=True))

    def test_baseline_lists_rallies_stages_and_rival(self):
        rows = {1: [("Ali", 612.0), ("Bora", 600.0)], 2: [("Bora", 590.0), ("Cem", 619.5)]}
        history = {"drivers": {"ali": [("160", "gravel", 1.04), ("150", "gravel", 1.06)]}, "class_ratio": {},
                   "rally_names": {"160": "Etap 1 - Neticeler - 2025-Türkiye Ralli Şampiyonası-5 Eskişehir Rallisi"}}
        result = calculate_live_baseline(
            {"rally_id": 171, "stages": [{"stage_number": 1}, {"stage_number": 2}]}, history, driver_name="Ali",
            driver_id="ali", normalized_class="Rally3", stage_number=2, surface="gravel",
            rows_of=lambda stage: rows[stage["stage_number"]])
        item = explain_baseline({
            "baseline_details": result["details"], "predicted_time_seconds": result["seconds"],
            "predicted_ratio": result["ratio"], "normalized_class": "Rally3"}, "Ali", 2)
        self.assertEqual(item.method, "Baz Tahmin")
        self.assertIn("geçmiş 2 rallisi", item.text)
        self.assertIn("09:50:000 (Bora)", item.text)
        self.assertIn("%67 kadarı bu yarıştan, %33 kadarı geçmişten", item.text)
        current, past = item.tables[0][1], item.tables[1][1]
        self.assertEqual(current[0]["En hızlı sınıf rakibi"], "10:00:000 (Bora)")
        self.assertEqual([line["Ralli"] for line in past], ["2025 Eskişehir Rallisi", "Ralli 150"])

    def test_rally_name_shortening(self):
        heading = "Etap 1 - Neticeler - "
        for full, short in (
            (heading + "Petrol Ofisi Maxima 2023 Türkiye Ralli Şampiyonası-2-Yeşil Bursa Rallisi", "2023 Yeşil Bursa Rallisi"),
            (heading + "2025 - Mahalli 49. Hitit Rallisi", "2025 - Mahalli 49. Hitit Rallisi"),
            ("", ""),
        ):
            self.assertEqual(short_rally_name(full), short)

    def test_nothing_to_explain_without_a_calculated_time(self):
        self.assertEqual(explain_methods("Ali", 1), [])
        self.assertEqual(explain_methods("Ali", 1, prediction={"predicted_time_seconds": 600}), [])


class ExplanationScreenTests(unittest.TestCase):
    def setUp(self):
        original_path = sys.path[:]
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "segment"))
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), original_path))

    def test_decision_screen_shows_the_text_before_the_decision(self):
        app = AppTest.from_string("from pages.operations import render_decision\nrender_decision()", default_timeout=30)
        app.session_state["operation_rally_data"] = example()
        app.session_state["operation_loaded_url"] = app.session_state["operation_url"] = URL
        app.run()
        with patch("pages.operations.get_prediction_service", side_effect=RuntimeError("no database")):
            app.button(key="operation_calculate").click().run()
        self.assertFalse(app.exception)
        self.assertEqual([tab.label for tab in app.tabs], ["Km Bazlı", "Yüzde Bazlı", "Saha Bazlı"])
        shown = {item.label: item.value for item in app.metric}
        for block, method in zip(app.code, ("Km Bazlı", "Yüzde Bazlı", "Saha Bazlı")):
            self.assertTrue(block.value.splitlines()[0].endswith(f"{method}: {shown[method]}"))

    def test_manual_screen_names_the_driver_until_the_form_is_edited(self):
        app = AppTest.from_string(
            "from pages.prediction import _render_single_prediction\n_render_single_prediction()", default_timeout=30)
        app.session_state["manual_auto_url"] = URL
        with patch("src.scraper.tosfed_sonuc_scraper.TOSFEDSonucScraper.fetch_rally_from_url", return_value=example()):
            app.run()
            app.button(key="manual_auto_fetch").click().run()
        app.button(key="manual_auto_calculate").click().run()
        self.assertFalse(app.exception)
        text = next(item.value for item in app.code if "Yüzde Bazlı:" in item.value)
        self.assertTrue(text.startswith("Ali · SS3 · Yüzde Bazlı: "))
        self.assertIn("(Bora)", text)

        app.text_input(key="manual_ref_1_driver").set_value("10:30:0").run()
        app.button(key="manual_calc_run").click().run()
        self.assertFalse(app.exception)
        text = next(item.value for item in app.code if "Yüzde Bazlı:" in item.value)
        self.assertTrue(text.startswith("Pilot · Hedef etap · Yüzde Bazlı: "))
        self.assertIn("elle girildi", text)
        self.assertNotIn("süper ralli", text)

    def test_live_table_explains_the_selected_driver(self):
        script = "from pages.live_rally import render\nrender()"
        event = Mock()
        event.selection.rows = [0]
        with patch("src.scraper.tosfed_sonuc_scraper.TOSFEDSonucScraper.fetch_live_snapshot", return_value=example()), \
                patch("pages.live_rally.get_prediction_service", return_value=None):
            app = AppTest.from_string(script, default_timeout=30).run()
            app.text_input(key="race_watch_input").set_value(URL).run()
            app.button(key="race_watch_start").click().run()
            app.selectbox(key="race_watch_stage").set_value(3).run()
            self.assertFalse(app.exception)
            self.assertFalse(app.tabs)  # Nothing is open until a row is ticked.
            with patch("pages.live_rally.st.dataframe", return_value=event):
                app.run()
            self.assertFalse(app.exception)
            self.assertIn("Aynı Parkur", [tab.label for tab in app.tabs])
            self.assertTrue(app.code[0].value.startswith("Ali · SS3 · Km Bazlı"))


if __name__ == "__main__":
    unittest.main()
