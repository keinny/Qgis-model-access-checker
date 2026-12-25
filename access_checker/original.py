# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""The original access check, step by step:

1. Buffer all parcels and dissolve the result.
2. Cut the parcels out, which leaves the roads, gaps and outer edge.
3. Pick every parcel that touches what is left, even at one point.
4. Cut those parcels out of the layer. What remains is locked.

It uses the same QGIS tools and settings as the first version, in the layer's
own units, so that the locked parcels come out the same.

One thing is left out: rounding in step 4 can leave specks, far too small to see,
of parcels that step 3 already gave access. They are not reported as locked.
"""

from qgis.core import (
    QgsApplication, QgsFeature, QgsField, QgsFields, QgsMemoryProviderUtils, QgsProcessingException,
    QgsProcessingMultiStepFeedback,
)
from qgis.PyQt.QtCore import QVariant

from .core import CHECK, NO, NOTES, YES, Cancelled

TOUCHES = 4         # number of the "touch" option in the QGIS location tools

TOUCHES_NOTE = "Touches open land"
LOCKED_NOTE = "Does not touch open land"
COVERED_NOTE = "Does not touch open land, but lies under parcels that do"


def check_original(features, wkb_type, crs, distance, context, feedback):
    """Judge each feature. Returns a list of (answer, note, locked geometry or None)."""
    fields = QgsFields()
    fields.append(QgsField("number", QVariant.Int))
    parcels = QgsMemoryProviderUtils.createMemoryLayer("parcels", fields, wkb_type, crs)
    rows = []
    for number, feature in enumerate(features):
        row = QgsFeature(fields)
        row.setGeometry(feature.geometry())
        row.setAttributes([number])
        rows.append(row)
    parcels.dataProvider().addFeatures(rows)
    parcels.updateExtents()

    steps = QgsProcessingMultiStepFeedback(4, feedback)

    def run(step, tool, **settings):
        if feedback.isCanceled():
            raise Cancelled()
        steps.setCurrentStep(step)
        algorithm = QgsApplication.processingRegistry().createAlgorithmById(tool)
        if algorithm is None:
            raise QgsProcessingException(f"The QGIS tool {tool} is not available.")
        settings["OUTPUT"] = "memory:"
        results, ok = algorithm.run(settings, context, steps)
        if feedback.isCanceled():
            raise Cancelled()
        if not ok:
            raise QgsProcessingException(f"The QGIS tool {tool} stopped. The log above gives the reason.")
        return context.getMapLayer(results["OUTPUT"])

    grown = run(0, "native:buffer", INPUT=parcels, DISTANCE=distance, SEGMENTS=5, END_CAP_STYLE=0,
                JOIN_STYLE=0, MITER_LIMIT=2, DISSOLVE=True)
    open_land = run(1, "native:difference", INPUT=grown, OVERLAY=parcels)
    touching = run(2, "native:extractbylocation", INPUT=parcels, PREDICATE=[TOUCHES], INTERSECT=open_land)
    remaining = run(3, "native:difference", INPUT=parcels, OVERLAY=touching)

    has_access = {row["number"] for row in touching.getFeatures()}
    locked = {row["number"]: row.geometry() for row in remaining.getFeatures()}
    results = []
    for number, feature in enumerate(features):
        if feature.geometry().isNull() or feature.geometry().isEmpty():
            results.append((CHECK, NOTES["empty"], None))
        elif number in has_access:
            results.append((YES, TOUCHES_NOTE, None))
        elif number in locked:
            results.append((NO, LOCKED_NOTE, locked[number]))
        else:
            results.append((CHECK, COVERED_NOTE, None))
    return results
