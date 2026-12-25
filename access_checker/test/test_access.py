# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests on made-up parcels. Run from the folder above the plugin:

    QT_QPA_PLATFORM=offscreen python3 -m unittest access_checker.test.test_access
"""

import unittest

from qgis.core import (
    QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY,
    QgsProcessingContext, QgsProcessingFeedback, QgsProject, QgsRectangle, QgsVectorLayer,
)

from access_checker import core
from access_checker.algorithm import CheckAccessAlgorithm
from access_checker.provider import AccessCheckerProvider
from qgis.analysis import QgsNativeAlgorithms

APP = QgsApplication.instance() or QgsApplication([], True)
APP.initQgis()
if QgsApplication.processingRegistry().providerById("native") is None:
    QgsApplication.processingRegistry().addProvider(QgsNativeAlgorithms())

X0, Y0 = 640000, 8290000        # an arbitrary spot in UTM 35S


def box(x1, y1, x2, y2):
    return QgsGeometry.fromRect(QgsRectangle(X0 + x1, Y0 + y1, X0 + x2, Y0 + y2))


def line(*points):
    return QgsGeometry.fromWkt("LineString(%s)" % ",".join(f"{X0 + x} {Y0 + y}" for x, y in points))


def block(x, y, columns=3, rows=3, size=30):
    """A grid of square plots that touch each other, row by row from the bottom."""
    return [box(x + c * size, y + r * size, x + (c + 1) * size, y + (r + 1) * size)
            for r in range(rows) for c in range(columns)]


def answers(*args, **kwargs):
    return [answer for answer, *_rest in core.check_access(*args, **kwargs)]


class GapTests(unittest.TestCase):
    def test_only_the_middle_plot_is_locked(self):
        self.assertEqual(answers(block(0, 0)), ["Check"] * 4 + ["No"] + ["Check"] * 4)

    def test_gap_between_blocks_is_a_road(self):
        result = answers(block(0, 0) + block(105, 0))       # 15 m apart
        self.assertEqual(result[:9], ["Check", "Check", "Yes", "Check", "No", "Yes", "Check", "Check", "Yes"])

    def test_sliver_between_plots_is_not_access(self):
        plots = block(0, 0)
        plots[4] = box(30.4, 30.4, 59.6, 59.6)
        self.assertEqual(answers(plots)[4], "No")

    def test_access_of_exactly_the_narrowest_width(self):
        plots = block(0, 0)
        plots[7] = box(33, 60, 60, 90)                      # leaves a 3 m lane to the middle plot
        self.assertEqual(answers(plots, width=3)[4], "Yes")
        self.assertEqual(answers(plots, width=3.5)[4], "No")

    def test_missing_plot_is_flagged(self):
        plots = block(0, 0, 5, 5)
        del plots[12]                                       # neighbours of the hole are otherwise locked
        result = core.check_access(plots)
        self.assertEqual(result[7][:2], ("Check", core.NOTES[core.ENCLOSED]))

    def test_step_in_outer_edge_is_not_a_road(self):
        plots = block(0, 0)
        del plots[8]
        self.assertNotIn("Yes", answers(plots))

    def test_corner_touch_is_not_access(self):
        plots = block(0, 0)
        del plots[8]                                        # middle plot now meets open land at a corner only
        self.assertEqual(answers(plots)[4], "No")
        self.assertEqual(answers(plots, width=0)[4], "No")

    def test_narrowest_access_of_zero(self):
        plots = block(0, 0)
        plots[4] = box(30.4, 30.4, 59.6, 59.6)
        self.assertEqual(answers(plots, width=0)[4], "Check")       # the thin gap counts, but leads nowhere
        # Rounding must not turn the outer edge into a road, whichever way the plots lie.
        for angle in range(0, 90, 7):
            plots = block(0, 0, 6, 3)
            for plot in plots:
                plot.rotate(angle, QgsPointXY(X0, Y0))
            self.assertEqual(answers(plots, width=0), ["Check"] * 7 + ["No"] * 4 + ["Check"] * 7, angle)


class RoadTests(unittest.TestCase):
    def test_front_row_has_access_and_back_row_has_not(self):
        plots = block(0, 0, 5, 2, size=12)
        road = line((-50, -5), (100, -5))                   # the back row is within 20 m but blocked
        # The two end plots of the back row can be reached over the open land beside the block.
        self.assertEqual(answers(plots, [road]), ["Yes"] * 5 + ["Yes", "No", "No", "No", "Yes"])

    def test_distant_road(self):
        self.assertEqual(answers(block(0, 0, 1, 1), [line((-50, -25), (100, -25))]), ["No"])

    def test_road_polygon(self):
        self.assertEqual(answers(block(0, 0, 1, 2), [box(-50, -10, 100, 0)]), ["Yes", "No"])

    def test_road_through_a_parcel(self):
        result = core.check_access([box(0, 0, 500, 500)], [line((-50, 250), (600, 250))])
        self.assertEqual(result[0][0], "Yes")

    def test_no_roads(self):
        self.assertEqual(answers(block(0, 0, 1, 1), []), ["No"])


class WidthTests(unittest.TestCase):
    def widths(self, *args, **kwargs):
        return [None if width is None else round(width, 2)
                for _answer, _note, _front, width in core.check_access(*args, **kwargs)]

    def test_straight_road_at_any_angle(self):
        for gap in (4, 8.5, 12, 30):
            for angle in (0, 17, 45, 71):
                plots = block(0, 0) + block(90 + gap, 0)
                for plot in plots:
                    plot.rotate(angle, QgsPointXY(X0, Y0))
                n = None
                self.assertEqual(self.widths(plots), [n, n, gap, n, n, gap, n, n, gap,
                                                      gap, n, n, gap, n, n, gap, n, n], (gap, angle))

    def test_plot_on_two_roads_gets_the_narrower(self):
        plots = block(0, 0) + block(105, 0) + block(0, 98) + block(105, 98)     # 15 m and 8 m roads
        widths = self.widths(plots)
        self.assertEqual((widths[2], widths[5], widths[6], widths[8]), (15, 15, 8, 8))

    def test_closed_end_of_a_road(self):
        # A 10 m road, 36 m long, that ends at the last plot.
        plots = [box(0, 0, 36, 30), box(0, 40, 36, 70), box(36, 0, 66, 70)]
        self.assertEqual(self.widths(plots)[2], 10)
        plots.append(box(-30, 0, -5, 70))                   # a parcel across the open end
        self.assertEqual(self.widths(plots, reach=25)[2], 10)

    def test_side_street_opposite_is_ignored(self):
        # An 18 m road with a 6 m side street, closed at its far end, facing the first plot.
        plots = [box(0, 0, 40, 30), box(-20, 48, 17, 60), box(23, 48, 60, 60), box(-20, 60, 60, 70)]
        self.assertEqual(self.widths(plots)[0], 18)

    def test_narrowing_road_and_pinch(self):
        taper = [box(0, 0, 60, 30), QgsGeometry.fromWkt(
            f"Polygon(({X0} {Y0 + 50},{X0 + 60} {Y0 + 40},{X0 + 60} {Y0 + 80},{X0} {Y0 + 80},{X0} {Y0 + 50}))")]
        self.assertAlmostEqual(self.widths(taper)[0], 10, delta=0.1)
        pinch = [box(0, 0, 60, 30), box(0, 45, 60, 80), box(20, 41, 26, 45)]
        self.assertEqual(self.widths(pinch)[0], 11)

    def test_nothing_opposite(self):
        self.assertEqual(self.widths(block(0, 0, 1, 1), [line((-50, -5), (100, -5))]), [None])

    def test_with_road_layer(self):
        plots = block(0, 0, 3, 1) + block(0, 39, 3, 1)
        self.assertEqual(self.widths(plots, [line((-50, 34), (150, 34))]), [9] * 6)

    def test_notes(self):
        self.assertEqual(core.road_note(8.5, 12), "Road reserve is 8.5 m wide. It is advised to have roads that are "
                                                  "at least 12 m wide.")
        self.assertIn("meets", core.road_note(12, 12))
        self.assertIn("meets", core.road_note(11.98, 12))        # drawn as 12.0 m
        self.assertIn("advised to have", core.road_note(11.9, 12))
        self.assertIsNone(core.road_note(None, 12))


class ReserveTests(unittest.TestCase):
    def test_total_width_and_square_ends(self):
        for width in (12, 20):
            reserve = core.road_reserve([line((0, 0), (100, 0))], width)
            self.assertEqual(len(reserve), 1)
            self.assertAlmostEqual(reserve[0].area(), 100 * width, places=3)

    def test_no_notches_where_roads_meet(self):
        reserve = core.road_reserve([line((0, 0), (50, 0)), line((50, 0), (80, 40)), line((50, 0), (60, -50))], 12)
        self.assertEqual(len(reserve), 1)
        circle = QgsGeometry.fromPointXY(QgsPointXY(X0 + 50, Y0)).buffer(5.9, 8)
        self.assertTrue(reserve[0].contains(circle))

    def depths(self, shapes, lines, width=12):
        reserve = core.road_reserve(lines, width)
        return [round(depth, 2) for depth in core.reserve_depths(shapes, lines, reserve, width)]

    def test_depths(self):
        road = [line((0, 0), (100, 0))]
        plots = [box(0, 6, 30, 40),             # exactly on the edge of the reserve
                 box(30, 4.2, 60, 40),          # 1.8 m inside
                 box(0, -40, 30, -10),          # clear
                 box(60, -40, 90, 5),           # the road runs through it
                 box(102, -20, 130, 20)]        # beyond the end of the road
        self.assertEqual(self.depths(plots, road), [0, 1.8, 0, 6, 0])
        self.assertEqual(self.depths(plots, road, 24), [6, 7.8, 2, 12, 0])

    def test_notes(self):
        self.assertEqual(core.reserve_note(1.8, 12), "Parcel reaches 1.8 m into the 12 m road reserve.")
        self.assertIn("centre line", core.reserve_note(6, 12))
        self.assertIsNone(core.reserve_note(0, 12))
        self.assertIsNone(core.reserve_note(None, 12))


class RobustnessTests(unittest.TestCase):
    def test_bad_shapes(self):
        bow_tie = QgsGeometry.fromWkt(
            f"Polygon(({X0} {Y0},{X0 + 30} {Y0 + 30},{X0 + 30} {Y0},{X0} {Y0 + 30},{X0} {Y0}))")
        result = core.check_access([bow_tie, QgsGeometry()])
        self.assertEqual(result[1][:2], ("Check", core.NOTES["empty"]))
        self.assertEqual(len(result), 2)

    def test_no_parcels(self):
        self.assertEqual(core.check_access([]), [])

    def test_bad_settings(self):
        with self.assertRaises(ValueError):
            core.check_access(block(0, 0), reach=2, width=3)

    def test_cancel(self):
        with self.assertRaises(core.Cancelled):
            core.check_access(block(0, 0), cancelled=lambda: True)


class AlgorithmTests(unittest.TestCase):
    def layer(self, shapes, crs="EPSG:32735", kind="Polygon", fields="field=plot:integer"):
        layer = QgsVectorLayer(f"{kind}?crs={crs}&{fields}", "test", "memory")
        transform = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:32735"), layer.crs(),
                                           QgsProject.instance())
        features = []
        for number, shape in enumerate(shapes):
            feature = QgsFeature(layer.fields())
            shape = QgsGeometry(shape)
            shape.transform(transform)
            feature.setGeometry(shape)
            feature.setAttributes([number] + [None] * (layer.fields().count() - 1))
            features.append(feature)
        layer.dataProvider().addFeatures(features)
        layer.updateExtents()
        return layer

    def run_tool(self, **parameters):
        self.provider = AccessCheckerProvider()
        self.provider.loadAlgorithms()
        algorithm = CheckAccessAlgorithm()
        algorithm.initAlgorithm()
        context = QgsProcessingContext()
        context.setProject(QgsProject.instance())
        settings = {"REACH": 20, "WIDTH": 3, "CHECKED": "memory:", "LOCKED": "memory:"}
        settings.update(parameters)
        result, ok = algorithm.run(settings, context, QgsProcessingFeedback())
        self.assertTrue(ok)
        return result, context

    def test_projected_and_geographic_agree(self):
        plots = block(0, 0) + block(105, 0)
        expected = answers(plots)
        for crs in ("EPSG:32735", "EPSG:4326"):
            parcels = self.layer(plots, crs)
            result, context = self.run_tool(PARCELS=parcels)
            checked = context.getMapLayer(result["CHECKED"])
            self.assertEqual([f["access"] for f in checked.getFeatures()], expected)
            self.assertEqual([f["plot"] for f in checked.getFeatures()], list(range(18)))
            self.assertEqual(checked.crs(), parcels.crs())
            self.assertEqual(context.getMapLayer(result["LOCKED"]).featureCount(), 2)
            self.assertEqual(result["NO_COUNT"], 2)

    def test_roads_in_another_crs(self):
        result, _context = self.run_tool(
            PARCELS=self.layer(block(0, 0, 3, 2)),
            ROADS=self.layer([line((-50, -5), (150, -5))], "EPSG:4326", "LineString"))
        self.assertEqual((result["YES_COUNT"], result["NO_COUNT"]), (3, 3))

    def original(self, shapes):
        result, context = self.run_tool(PARCELS=self.layer(shapes), METHOD=1)
        checked = context.getMapLayer(result["CHECKED"])
        locked = [f["plot"] for f in context.getMapLayer(result["LOCKED"]).getFeatures()]
        return [f["access"] for f in checked.getFeatures()], locked

    def test_original_method(self):
        # The expected locked plots are what the first version of the tool gave for the same layouts.
        self.assertEqual(self.original(block(0, 0)), (["Yes"] * 4 + ["No"] + ["Yes"] * 4, [4]))
        self.assertEqual(self.original(block(0, 0) + block(105, 0))[1], [4, 13])
        corner = block(0, 0)
        del corner[8]
        self.assertEqual(self.original(corner)[1], [])
        sliver = block(0, 0)
        sliver[4] = box(30.4, 30.4, 59.6, 59.6)
        self.assertEqual(self.original(sliver)[1], [])
        parent = block(0, 0) + [box(0, 0, 90, 90)]
        self.assertEqual(self.original(parent), (["Yes"] * 4 + ["Check"] + ["Yes"] * 5, []))

    def test_road_columns_in_both_methods(self):
        for method in (0, 1):
            result, context = self.run_tool(PARCELS=self.layer(block(0, 0) + block(98, 0)), METHOD=method)
            rows = list(context.getMapLayer(result["CHECKED"]).getFeatures())
            self.assertEqual((rows[2]["road_m"], result["NARROW_COUNT"]), (8, 6))
            self.assertIn("at least 12 m", rows[2]["road_note"])
            self.assertFalse(rows[4]["road_note"])

    def test_reserve_layer(self):
        plots = block(0, 0, 3, 1) + block(0, 38, 3, 1)          # 8 m apart, so 2 m inside a 12 m reserve
        for crs in ("EPSG:32735", "EPSG:4326"):
            roads = self.layer([line((0, 34), (90, 34))], crs, "LineString")
            result, context = self.run_tool(PARCELS=self.layer(plots, crs), ROADS=roads, RESERVE="memory:")
            rows = list(context.getMapLayer(result["CHECKED"]).getFeatures())
            for row in rows:
                self.assertAlmostEqual(row["rsv_in_m"], 2, delta=0.02)
            self.assertEqual((result["RESERVE_COUNT"], result["NARROW_COUNT"]), (6, 6))
            drawn = context.getMapLayer(result["RESERVE"])
            self.assertEqual((drawn.featureCount(), drawn.crs().authid()), (1, crs))

    def test_no_reserve_without_centre_lines(self):
        result, context = self.run_tool(PARCELS=self.layer(block(0, 0)), RESERVE="memory:")
        self.assertNotIn("RESERVE", result)
        self.assertFalse(next(context.getMapLayer(result["CHECKED"]).getFeatures())["rsv_in_m"])

    def test_original_method_refuses_roads(self):
        algorithm = CheckAccessAlgorithm()
        algorithm.initAlgorithm()
        ok, message = algorithm.checkParameterValues(
            {"PARCELS": self.layer(block(0, 0)), "ROADS": self.layer([line((0, 0), (9, 9))], kind="LineString"),
             "METHOD": 1, "CHECKED": "memory:"}, QgsProcessingContext())
        self.assertFalse(ok)
        self.assertIn("does not use roads", message)

    def test_existing_column_is_kept(self):
        parcels = self.layer(block(0, 0), fields="field=plot:integer&field=Access:string")
        result, context = self.run_tool(PARCELS=parcels)
        names = context.getMapLayer(result["CHECKED"]).fields().names()
        self.assertEqual(names, ["plot", "Access", "access_2", "acc_note", "front_m", "road_m", "road_note",
                                 "rsv_in_m", "rsv_note"])


if __name__ == "__main__":
    unittest.main()
