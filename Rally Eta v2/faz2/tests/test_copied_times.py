"""Times copied from an earlier pass must never be used as a reference."""

import copy
import unittest

from src.prediction.copied_times import COPIED_STATUS, is_copied_time, mark_copied_times
from src.prediction.live_rally import calculate_rally_tables
from src.prediction.result_eligibility import is_reference_result

FIRST = {1: "10:00:0", 2: "10:10:0", 3: "10:20:0", 4: "10:30:0", 5: "18:42:5", 6: "10:50:0", 7: "11:00:0"}
OTHER = {car: f"0{5 + car // 6}:{(car * 5) % 60:02d}:0" for car in FIRST}


def rally(second, second_name="ÖE3 - Orman - 2 - 12.0km"):
    def stage(number, name, km, times):
        return {"stage_number": number, "stage_name": name, "stage_length_km": km, "results": [
            {"car_number": f"#{car}", "driver_name": f"Pilot {car}", "car_class": "3", "time_str": value, "status": "OK"}
            for car, value in times.items()]}
    return {"rally_id": 1, "rally_name": "Test", "surface": "gravel", "stages": [
        stage(1, "ÖE1 - Orman - 1 - 12.0km", 12.0, FIRST), stage(2, "ÖE2 - Sahil - 1 - 6.0km", 6.0, OTHER),
        stage(3, second_name, 12.0, second)]}


def second_pass(copied):
    real = {car: f"{value[:-1]}3" for car, value in FIRST.items()}
    real[5] = "10:45:3"
    return {car: FIRST[car] if car in copied else value for car, value in real.items()}


class CopiedTimeTests(unittest.TestCase):
    def marked(self, data):
        return {row["car_number"] for stage in data["stages"] for row in stage["results"] if is_copied_time(row)}

    def test_three_identical_times_are_marked_on_the_later_pass_only(self):
        data = rally(second_pass({5, 6, 7}))
        self.assertEqual(mark_copied_times(data["stages"]), 3)
        self.assertEqual(self.marked(data), {"#5", "#6", "#7"})
        self.assertTrue(all(is_reference_result(row) for row in data["stages"][0]["results"]))
        self.assertFalse(is_reference_result(data["stages"][2]["results"][4]))
        self.assertEqual(data["stages"][2]["results"][4]["time_str"], "18:42:5")
        again = copy.deepcopy(data)
        self.assertEqual(mark_copied_times(data["stages"]), 0)
        self.assertEqual(data, again)

    def test_one_or_two_equal_times_can_be_chance(self):
        data = rally(second_pass({6, 7}))
        self.assertEqual(mark_copied_times(data["stages"]), 0)

    def test_equal_times_on_another_course_are_kept(self):
        data = rally(second_pass({5, 6, 7}), "ÖE3 - Yayla - 1 - 12.0km")
        self.assertEqual(mark_copied_times(data["stages"]), 0)

    def test_copied_driver_gets_an_estimate_instead_of_the_first_pass_trouble(self):
        data = rally(second_pass({5, 6, 7}))
        mark_copied_times(data["stages"])
        row = next(item for item in calculate_rally_tables(data)[3] if item["Pilot"] == "Pilot 5")
        self.assertEqual(row["Gerçek Derece"], "—")
        self.assertNotEqual(row["Saha Bazlı"], "—")
        self.assertIn("18:42:5 önceki geçişten verilmiş", row["Açıklama"])
        self.assertEqual(data["stages"][2]["results"][4]["status"], COPIED_STATUS)

    def test_copied_time_is_no_reference_for_other_stages(self):
        data = rally(second_pass({5, 6, 7}))
        mark_copied_times(data["stages"])
        without = copy.deepcopy(data)
        without["stages"][2]["results"] = [row for row in without["stages"][2]["results"] if not is_copied_time(row)]
        pick = lambda rally_data: {row["Pilot"]: (row["Saha Bazlı"], row["Yüzde Bazlı"], row["Km Bazlı"])
                                   for row in calculate_rally_tables(rally_data, all_completed_stages=True)[2]}
        self.assertEqual(pick(data), pick(without))
        row = next(item for item in calculate_rally_tables(data, all_completed_stages=True)[2] if item["Pilot"] == "Pilot 6")
        self.assertIn("verilmiş dereceler hesap dışında: SS3", row["Açıklama"])


if __name__ == "__main__":
    unittest.main()
