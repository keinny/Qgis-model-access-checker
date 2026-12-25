# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""Processing algorithm: reads the layers, runs the check and writes the results."""

import os

from qgis.core import (
    QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature,
    QgsFeatureRequest, QgsFeatureSink, QgsField, QgsFields, QgsFillSymbol, QgsGeometry, QgsProcessing,
    QgsProcessingAlgorithm, QgsProcessingException, QgsProcessingFeatureSource,
    QgsProcessingLayerPostProcessorInterface, QgsProcessingOutputNumber, QgsProcessingParameterFeatureSink,
    QgsProcessingParameterEnum, QgsProcessingParameterFeatureSource,
    QgsProcessingParameterNumber, QgsRectangle, QgsRendererCategory,
    QgsSingleSymbolRenderer, QgsUnitTypes, QgsWkbTypes,
)
from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QIcon

from . import core
from .original import check_original

HELP = """<p>Finds parcels that have no road access, also called locked or landlocked parcels.</p>
<p>There are two methods.</p>
<p><b>Original method</b>: buffers all parcels by the search distance, cuts the parcels out, and gives access to
every parcel that touches what is left, even at one point or along a thin drawing gap. Everything else is locked.
Land at the edge of the layer counts as access. The distance is in the layer's own units. It uses no road layer and
no narrowest access.</p>
<p><b>Stricter check</b>: the settings below.</p>
<p><b>With a road layer</b> a parcel has access when it faces a road within the search distance and no
other parcel is in the way. Roads can be lines or polygons.</p>
<p><b>Without a road layer</b> the gaps between parcels are taken to be roads.</p>
<p>The result is a copy of the parcels with these new columns:</p>
<ul>
<li><b>access</b>: Yes, No or Check. Check means that the parcels alone cannot give the answer: the parcel
opens only onto land at the edge of the layer, or onto a gap closed in on all sides, which may be a plot
missing from the layer.</li>
<li><b>acc_note</b>: the reason.</li>
<li><b>front_m</b>: the length of its boundary on open land, in metres (stricter check only).</li>
<li><b>road_m</b>: the width of the road reserve in front of the parcel, in metres. It is measured straight across
to the nearest parcel on the other side, at the narrowest place, and is empty if there is no parcel to measure to.</li>
<li><b>road_note</b>: whether the road reserve is at least the advised width.</li>
<li><b>rsv_in_m</b>: how far the parcel reaches into the road reserve drawn from the centre lines, in metres. It is 0
if the parcel is clear of it, and empty without centre lines.</li>
<li><b>rsv_note</b>: a note on parcels that reach into it.</li>
</ul>
<p><b>Search distance</b>: with a road layer, how far a parcel may be from the road line. Without one, gaps up
to twice this distance are taken to be roads.</p>
<p><b>Narrowest access</b>: narrower gaps and shorter frontages are ignored, which also hides small drawing
errors between parcels. At 0, any gap of 10 cm or more counts.</p>
<p><b>Road reserve from centre lines</b>: if the road layer has lines, they are taken to be road centre lines and a
road reserve is drawn around them. Its total width is the road reserve width below, so 12 m gives 6 m on each
side.</p>
<p><b>Road reserve width</b>: 12 m, or a figure you choose. It is advised to have roads that are at least 12 m wide. Narrower road reserves get a
note. This does not change the access answer. Both methods measure the road reserve in the same way, and only gaps
of at least the narrowest access are measured.</p>
<p>Your own layers are never changed. The answer is only as good as the drawing: it does not prove a legal
right of way.</p>"""

COLOURS = ((core.NO, "No access", "215,48,39"), (core.CHECK, "Check", "253,190,80"),
           (core.YES, "Has access", "166,217,150"))


class _Styler(QgsProcessingLayerPostProcessorInterface):
    """Colours the result by answer when it is added to the map."""

    def __init__(self, field):
        super().__init__()
        self.field = field

    def postProcessLayer(self, layer, context, feedback):  # noqa: N802 (QGIS API name)
        categories = []
        for value, label, colour in COLOURS:
            symbol = QgsFillSymbol.createSimple(
                {"color": colour + ",200", "outline_color": "70,70,70,255", "outline_width": "0.2"})
            categories.append(QgsRendererCategory(value, symbol, label))
        layer.setRenderer(QgsCategorizedSymbolRenderer(self.field, categories))
        layer.triggerRepaint()


class _ReserveStyler(QgsProcessingLayerPostProcessorInterface):
    """Shows the road reserve see-through, so that parcels under it stay visible."""

    def postProcessLayer(self, layer, context, feedback):  # noqa: N802 (QGIS API name)
        layer.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
            {"color": "90,100,110,90", "outline_color": "40,50,60,255", "outline_style": "dash"})))
        layer.triggerRepaint()


class CheckAccessAlgorithm(QgsProcessingAlgorithm):
    PARCELS, ROADS, REACH, WIDTH, ADVISED = "PARCELS", "ROADS", "REACH", "WIDTH", "ADVISED"
    METHOD, CHECKED, LOCKED, RESERVE = "METHOD", "CHECKED", "LOCKED", "RESERVE"
    STRICT, ORIGINAL = 0, 1

    def __init__(self):
        super().__init__()
        self.styler = None      # QGIS does not keep a reference to these
        self.reserve_styler = None

    def createInstance(self):  # noqa: N802 (QGIS API name)
        return CheckAccessAlgorithm()

    def name(self):
        return "checkaccess"

    def displayName(self):  # noqa: N802 (QGIS API name)
        return "Find parcels without road access"

    def shortHelpString(self):  # noqa: N802 (QGIS API name)
        return HELP

    def tags(self):
        return ["access", "road", "parcel", "plot", "landlocked", "locked", "cadastre", "frontage"]

    def icon(self):
        return QIcon(os.path.join(os.path.dirname(__file__), "icon.png"))

    def initAlgorithm(self, config=None):  # noqa: N802 (QGIS API name)
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.PARCELS, "Parcels", [QgsProcessing.TypeVectorPolygon]))
        self.addParameter(QgsProcessingParameterEnum(
            self.METHOD, "Method", ["Stricter check", "Original method"], defaultValue=self.STRICT))
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.ROADS, "Roads (leave empty to use the gaps between parcels)",
            [QgsProcessing.TypeVectorLine, QgsProcessing.TypeVectorPolygon], optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.REACH, "Search distance (metres)", QgsProcessingParameterNumber.Double, 20.0, False, 0.1))
        self.addParameter(QgsProcessingParameterNumber(
            self.WIDTH, "Narrowest access (metres)", QgsProcessingParameterNumber.Double, 3.0, False, 0.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.ADVISED, "Road reserve width, total (metres)", QgsProcessingParameterNumber.Double, 12.0, False, 0.1))
        self.addParameter(QgsProcessingParameterFeatureSink(self.CHECKED, "Checked parcels"))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.LOCKED, "Parcels without access only", optional=True, createByDefault=False))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.RESERVE, "Road reserve (needs road centre lines)", optional=True))
        self.addOutput(QgsProcessingOutputNumber("NO_COUNT", "Parcels without access"))
        self.addOutput(QgsProcessingOutputNumber("CHECK_COUNT", "Parcels to check"))
        self.addOutput(QgsProcessingOutputNumber("YES_COUNT", "Parcels with access"))
        self.addOutput(QgsProcessingOutputNumber("NARROW_COUNT", "Parcels on a road narrower than advised"))
        self.addOutput(QgsProcessingOutputNumber("RESERVE_COUNT", "Parcels that reach into the road reserve"))

    def checkParameterValues(self, parameters, context):  # noqa: N802 (QGIS API name)
        if self.parameterAsEnum(parameters, self.METHOD, context) == self.ORIGINAL:
            if parameters.get(self.ROADS):
                return False, "The original method does not use roads. Clear the road layer or use the stricter check."
        if (self.parameterAsDouble(parameters, self.WIDTH, context)
                > self.parameterAsDouble(parameters, self.REACH, context)):
            return False, "The narrowest access cannot be more than the search distance."
        return super().checkParameterValues(parameters, context)

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802 (QGIS API name)
        source = self.parameterAsSource(parameters, self.PARCELS, context)
        if source is None:
            raise QgsProcessingException(self.invalidSourceError(parameters, self.PARCELS))
        road_source = self.parameterAsSource(parameters, self.ROADS, context)
        if road_source is None and parameters.get(self.ROADS):
            raise QgsProcessingException(self.invalidSourceError(parameters, self.ROADS))
        original = self.parameterAsEnum(parameters, self.METHOD, context) == self.ORIGINAL
        reach = self.parameterAsDouble(parameters, self.REACH, context)
        width = self.parameterAsDouble(parameters, self.WIDTH, context)
        advised = self.parameterAsDouble(parameters, self.ADVISED, context)

        crs = source.sourceCrs()
        skip_checks = QgsProcessingFeatureSource.FlagSkipGeometryValidityChecks
        features = list(source.getFeatures(QgsFeatureRequest(), skip_checks))
        try:
            results, shapes, roads, metric = self._strict(source, features, road_source, reach, width, context, feedback, skip_checks)
            if original:        # keep only the road widths of the stricter check
                results = [(answer, note, None, strict[3], shape) for (answer, note, shape), strict in zip(
                    check_original(features, source.wkbType(), crs, reach, context, feedback), results)]
        except core.Cancelled:
            return {}

        centre_lines = [road for road in roads or [] if road.type() == QgsWkbTypes.LineGeometry]
        reserve, depths = [], [None] * len(features)
        if centre_lines:
            reserve = core.road_reserve(centre_lines, advised)
            depths = core.reserve_depths(shapes, centre_lines, reserve, advised)

        fields, answer_field = self._output_fields(source.fields())
        checked, checked_id = self.parameterAsSink(
            parameters, self.CHECKED, context, fields, source.wkbType(), crs)
        if checked is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, self.CHECKED))
        locked, locked_id = self.parameterAsSink(
            parameters, self.LOCKED, context, fields, source.wkbType(), crs)

        counts = {core.YES: 0, core.CHECK: 0, core.NO: 0}
        measured = narrow = inside = 0
        for feature, (answer, note, frontage, road_width, locked_shape), depth in zip(features, results, depths):
            counts[answer] += 1
            result = QgsFeature(fields)
            result.setGeometry(feature.geometry())
            measured += road_width is not None
            inside += bool(depth)
            narrow += road_width is not None and round(road_width, 1) < advised
            result.setAttributes(feature.attributes() + [
                answer, note, None if frontage is None else round(frontage, 2),
                None if road_width is None else round(road_width, 2), core.road_note(road_width, advised),
                None if depth is None else round(depth, 2), core.reserve_note(depth, advised)])
            if not checked.addFeature(result, QgsFeatureSink.FastInsert):
                raise QgsProcessingException(self.writeFeatureError(checked, parameters, self.CHECKED))
            if locked is not None and answer == core.NO:
                if locked_shape is not None:
                    result.setGeometry(locked_shape)
                if not locked.addFeature(result, QgsFeatureSink.FastInsert):
                    raise QgsProcessingException(self.writeFeatureError(locked, parameters, self.LOCKED))

        feedback.pushInfo(f"No access: {counts[core.NO]}\nCheck: {counts[core.CHECK]}\n"
                          f"Has access: {counts[core.YES]}")
        feedback.pushInfo(f"Road reserve measured in front of {measured} parcels. "
                          f"{narrow} are on a road narrower than {advised:g} m.")
        if narrow:
            feedback.pushWarning(f"It is advised to have roads that are at least {advised:g} m wide.")
        outputs = {}
        if centre_lines:
            feedback.pushInfo(f"{inside} parcels reach into the {advised:g} m road reserve.")
            outputs[self.RESERVE] = self._write_reserve(parameters, context, reserve, advised, metric, crs)
        elif roads:
            feedback.pushInfo("The road layer has no lines, so no road reserve was drawn.")
        if context.willLoadLayerOnCompletion(checked_id):
            self.styler = _Styler(answer_field)
            context.layerToLoadOnCompletionDetails(checked_id).setPostProcessor(self.styler)
        return {self.CHECKED: checked_id, self.LOCKED: locked_id, "NO_COUNT": counts[core.NO],
                "CHECK_COUNT": counts[core.CHECK], "YES_COUNT": counts[core.YES], "NARROW_COUNT": narrow,
                "RESERVE_COUNT": inside, **outputs}

    def _strict(self, source, features, road_source, reach, width, context, feedback, flags):
        crs = source.sourceCrs()
        metric = self._metric_crs(source, context, feedback)
        shapes = self._transformed(features, crs, metric, context)
        unusable = sum(1 for shape in shapes if shape.isNull())
        if unusable:
            feedback.pushWarning(f"{unusable} parcels have no usable shape. They are marked Check.")

        roads = None
        if road_source is not None:
            roads = self._roads_near(road_source, shapes, metric, reach, context, flags)
            if not roads:
                feedback.pushWarning("No roads were found near the parcels. Check that both layers have the "
                                     "right coordinate system.")
        results = core.check_access(shapes, roads, reach, width, feedback.setProgress, feedback.isCanceled)
        return [result + (None,) for result in results], shapes, roads, metric

    def _write_reserve(self, parameters, context, reserve, width, metric, crs):
        fields = QgsFields()
        fields.append(QgsField("width_m", QVariant.Double, "", 12, 2))
        sink, sink_id = self.parameterAsSink(parameters, self.RESERVE, context, fields, QgsWkbTypes.MultiPolygon, crs)
        if sink is None:
            return None
        back = QgsCoordinateTransform(metric, crs, context.transformContext())
        for piece in reserve:
            feature = QgsFeature(fields)
            shape = QgsGeometry(piece)
            if metric != crs:
                shape.transform(back)
            shape.convertToMultiType()
            feature.setGeometry(shape)
            feature.setAttributes([width])
            if not sink.addFeature(feature, QgsFeatureSink.FastInsert):
                raise QgsProcessingException(self.writeFeatureError(sink, parameters, self.RESERVE))
        if context.willLoadLayerOnCompletion(sink_id):
            self.reserve_styler = _ReserveStyler()
            context.layerToLoadOnCompletionDetails(sink_id).setPostProcessor(self.reserve_styler)
        return sink_id

    @staticmethod
    def _metric_crs(source, context, feedback):
        """The parcels' own CRS if it is in metres, otherwise the UTM zone they lie in."""
        crs = source.sourceCrs()
        if not crs.isValid():
            feedback.pushWarning("The parcel layer has no coordinate system. Its units are taken to be metres.")
            return crs
        if not crs.isGeographic() and crs.mapUnits() == QgsUnitTypes.DistanceMeters:
            return crs
        extent = source.sourceExtent()
        if extent.isNull():
            return crs
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        centre = QgsCoordinateTransform(crs, wgs84, context.transformContext()).transform(extent.center())
        zone = min(max(int((centre.x() + 180) // 6) + 1, 1), 60)
        metric = QgsCoordinateReferenceSystem(f"EPSG:{(32700 if centre.y() < 0 else 32600) + zone}")
        feedback.pushInfo(f"Distances are measured in {metric.authid()}.")
        return metric

    @staticmethod
    def _transformed(features, crs, metric, context):
        transform = QgsCoordinateTransform(crs, metric, context.transformContext())
        shapes = []
        for feature in features:
            shape = core.polygons_only(feature.geometry())
            if not shape.isNull() and crs != metric:
                shape.transform(transform)
            shapes.append(shape)
        return shapes

    @staticmethod
    def _roads_near(source, shapes, metric, reach, context, flags):
        boxes = [shape.boundingBox() for shape in shapes if not shape.isNull()]
        if not boxes:
            return []
        area = QgsRectangle(boxes[0])
        for box in boxes[1:]:
            area.combineExtentWith(box)
        area.grow(reach)
        crs = source.sourceCrs()
        same = crs == metric or not crs.isValid() or not metric.isValid()
        transform = QgsCoordinateTransform(crs, metric, context.transformContext())
        roads = []
        request = QgsFeatureRequest()
        if same:
            request.setFilterRect(area)
        for feature in source.getFeatures(request, flags):
            road = QgsGeometry(feature.geometry())
            if road.isNull() or road.isEmpty():
                continue
            if not same:
                road.transform(transform)
            if road.boundingBox().intersects(area):
                roads.append(road if road.isGeosValid() else road.makeValid())
        return roads

    @staticmethod
    def _output_fields(source_fields):
        """Add the result columns, renaming them if the parcels already have such columns."""
        fields = QgsFields(source_fields)
        taken = {field.name().lower() for field in fields}
        names = []
        for name, kind, length, precision in (("access", QVariant.String, 10, 0),
                                              ("acc_note", QVariant.String, 100, 0),
                                              ("front_m", QVariant.Double, 12, 2),
                                              ("road_m", QVariant.Double, 12, 2),
                                              ("road_note", QVariant.String, 120, 0),
                                              ("rsv_in_m", QVariant.Double, 12, 2),
                                              ("rsv_note", QVariant.String, 120, 0)):
            unique, number = name, 2
            while unique.lower() in taken:
                unique, number = f"{name}_{number}", number + 1
            taken.add(unique.lower())
            names.append(unique)
            fields.append(QgsField(unique, kind, "", length, precision))
        return fields, names[0]
