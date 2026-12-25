# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""Width of the road reserve in front of a parcel, measured between facing parcels.

From points a few metres apart along the parcel's road frontage, a line runs
square across the road to the first parcel on the other side. The shortest line
is the width. Two cases need care:

* At the closed end of a road the line runs along the road, not across it. A
  second line, square to the first, is then the shorter one and gives the
  width. It is drawn at the middle of the first line, or a few metres ahead of
  the parcel if the first line meets nothing.
* If no parcel lies on the other side within the search distance, there is
  nothing to measure to and the width is not given.
"""

import math

from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsRectangle, QgsSpatialIndex

SPACING = 3.0           # metres between measurements
MOST_POINTS = 40        # measurements on one side of a parcel
SHORTEST_SIDE = 3.0     # shorter sides are splays and steps, not frontage
SAME_SIDE = math.radians(30)
AHEAD = 5.0             # metres in front of the parcel to look sideways when nothing is opposite
START = 0.01            # start a line just off the boundary


class RoadWidths:
    def __init__(self, shapes, farthest):
        self.shapes = shapes
        self.farthest = farthest
        self.index = QgsSpatialIndex()
        for number, shape in enumerate(shapes):
            if not shape.isEmpty():
                feature = QgsFeature(number)
                feature.setGeometry(shape)
                self.index.addFeature(feature)

    def measure(self, number, frontage):
        """Narrowest road reserve that parcel `number` faces, or None. frontage: its boundary on roads."""
        widths = [self._side_width(number, side) for side in _sides(frontage)]
        return min((width for width in widths if width is not None), default=None)

    def _side_width(self, number, side):
        length = sum(piece[4] for piece in side)
        if length < SHORTEST_SIDE:
            return None
        found, ends = [], []
        for x, y, dx, dy in _points(side, length):
            # Point the line away from the parcel.
            if self.shapes[number].contains(QgsPointXY(x - dy * START, y + dx * START)):
                dx, dy = -dx, -dy
            across = self._reach(x, y, -dy, dx, number)
            if across is not None:
                found.append((across, x - dy * across / 2, y + dx * across / 2, dx, dy))
            else:
                sideways = self._sideways(x - dy * AHEAD, y + dx * AHEAD, dx, dy)
                if sideways is not None:
                    ends.append(sideways)
        found.sort()
        for across, x, y, dx, dy in found:
            sideways = self._sideways(x, y, dx, dy)
            if sideways is None or sideways >= across:
                return across
            ends.append(sideways)
        return sorted(ends)[len(ends) // 2] if ends else None

    def _sideways(self, x, y, dx, dy):
        """Distance between the parcels on either side of a point, or None if one side is open."""
        one, other = self._reach(x, y, dx, dy), self._reach(x, y, -dx, -dy)
        return None if one is None or other is None else one + other

    def _reach(self, x, y, dx, dy, own=None):
        """Distance from a point to the first parcel in a direction, or None. Meeting parcel `own` gives None."""
        start = QgsPointXY(x + dx * START, y + dy * START)
        end = QgsPointXY(x + dx * self.farthest, y + dy * self.farthest)
        line = QgsGeometry.fromPolylineXY([start, end])
        origin = QgsGeometry.fromPointXY(start)
        nearest, met = None, None
        for number in self.index.intersects(QgsRectangle(start, end)):
            shared = line.intersection(self.shapes[number])
            if shared.isNull() or shared.isEmpty():
                continue
            distance = shared.distance(origin) + START
            if nearest is None or distance < nearest:
                nearest, met = distance, number
        return None if met is None or met == own else nearest


def _sides(frontage):
    """Split the frontage where it turns a corner. A side is a list of (x, y, dx, dy, length)."""
    merged = frontage.mergeLines()
    sides = []
    for part in merged.asGeometryCollection():
        points = part.asPolyline()
        side, before = [], None
        for a, b in zip(points, points[1:]):
            length = a.distance(b)
            if length < 1e-6:
                continue
            direction = math.atan2(b.y() - a.y(), b.x() - a.x())
            if before is not None and abs(math.remainder(direction - before, 2 * math.pi)) > SAME_SIDE:
                sides.append(side)
                side = []
            side.append((a.x(), a.y(), math.cos(direction), math.sin(direction), length))
            before = direction
        if side:
            sides.append(side)
    return sides


def _points(side, length):
    """Evenly spaced points along a side, with the direction of the side at each."""
    inset = min(0.25, length / 10)
    count = min(max(int(length / SPACING) + 1, 3), MOST_POINTS)
    for step in range(count):
        along = inset + (length - 2 * inset) * step / (count - 1)
        for x, y, dx, dy, piece in side:
            if along <= piece:
                yield x + dx * along, y + dy * along, dx, dy
                break
            along -= piece
