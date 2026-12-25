# SPDX-FileCopyrightText: 2026 Kenneth Nondo
# SPDX-License-Identifier: GPL-2.0-or-later
"""The access check itself. All geometries here share one CRS measured in metres.

Open land is the space next to the parcels that no parcel covers. A parcel has
access when a long enough stretch of its boundary lies on open land that is a
road, or looks like one.

* With a road layer, open land counts when it reaches a road within the search
  distance. A parcel behind another parcel is therefore not served by the road.
* Without one, gaps between parcels are taken to be roads. Land around the
  outside of the layer and gaps closed in on every side cannot be judged from
  the parcels alone, so they give the answer "Check".
"""

from qgis.core import Qgis, QgsFeature, QgsGeometry, QgsSpatialIndex, QgsWkbTypes

YES, CHECK, NO = "Yes", "Check", "No"

ROAD, EDGE, ENCLOSED = "road", "edge", "enclosed"

NOTES = {
    (YES, False): "Opens onto a gap between parcels",
    (YES, True): "Opens onto a road",
    (NO, False): "No open land along its boundary",
    (NO, True): "No road within reach, or other parcels are in the way",
    EDGE: "Opens only onto land at the edge of the layer",
    ENCLOSED: "Opens only onto a gap closed in on all sides",
    "crossed": "A road crosses the parcel",
    "empty": "No usable shape",
}

TOLERANCE = 0.05        # metres between a boundary and open land that still counts as touching
SEGMENTS = 8
MITRE_LIMIT = 5.0
MAX_NODES = 200         # size of the pieces that open land is cut into, for speed

try:
    _FLAT, _MITRE = Qgis.EndCapStyle.Flat, Qgis.JoinStyle.Miter
except AttributeError:
    _FLAT, _MITRE = QgsGeometry.CapFlat, QgsGeometry.JoinStyleMiter


class Cancelled(Exception):
    """The user stopped the run."""


def polygons_only(geometry):
    """Valid polygon parts of a geometry (an empty geometry if there are none)."""
    if geometry is None or geometry.isNull() or geometry.isEmpty():
        return QgsGeometry()
    geometry = QgsGeometry(geometry)
    if not geometry.isGeosValid():
        geometry = geometry.makeValid()
    if QgsWkbTypes.flatType(geometry.wkbType()) == QgsWkbTypes.GeometryCollection:
        geometry.convertGeometryCollectionToSubclass(QgsWkbTypes.PolygonGeometry)
    if geometry.type() != QgsWkbTypes.PolygonGeometry or geometry.isEmpty():
        return QgsGeometry()
    return geometry


def _parts(geometry):
    if geometry.isNull() or geometry.isEmpty():
        return []
    return [part for part in geometry.asGeometryCollection() if part.area() > 0]


def _grow(geometry, distance):
    """Buffer with square corners, so that growing and shrinking gives back the same corner."""
    if geometry.isNull() or geometry.isEmpty():
        return QgsGeometry()
    return polygons_only(geometry.buffer(distance, SEGMENTS, _FLAT, _MITRE, MITRE_LIMIT))


def _minus(geometry, other):
    if geometry.isNull() or geometry.isEmpty() or other.isNull() or other.isEmpty():
        return geometry
    return polygons_only(geometry.difference(other))


def _overlap(geometry, other):
    if geometry.isNull() or geometry.isEmpty() or other.isNull() or other.isEmpty():
        return QgsGeometry()
    return polygons_only(geometry.intersection(other))


def _drop_narrow(geometry, width):
    """Remove the places where a polygon is narrower than width."""
    if width <= 0 or geometry.isNull() or geometry.isEmpty():
        return geometry
    half = width * 0.49         # a little under half, so that a gap of exactly this width stays
    return _overlap(_grow(_grow(geometry, -half), half), geometry)


def _boundary(polygon):
    return QgsGeometry(polygon.constGet().boundary())


class _OpenLand:
    """Spatial index of open land, cut into small pieces and labelled by kind."""

    def __init__(self):
        self.index = QgsSpatialIndex()
        self.pieces = {}

    def add(self, geometry, kind):
        if geometry.isNull() or geometry.isEmpty():
            return
        for piece in _parts(geometry.buffer(TOLERANCE, 2).subdivide(MAX_NODES)):
            feature = QgsFeature(len(self.pieces))
            feature.setGeometry(piece)
            self.index.addFeature(feature)
            self.pieces[feature.id()] = (piece, kind)

    def frontage(self, polygon):
        """Length of the polygon's boundary on each kind of open land."""
        found = {}
        boundary = _boundary(polygon)
        for fid in self.index.intersects(polygon.boundingBox()):
            piece, kind = self.pieces[fid]
            shared = boundary.intersection(piece)
            if not shared.isNull() and shared.length() > 0:
                found.setdefault(kind, []).append(shared)
        return {kind: QgsGeometry.unaryUnion(lines).length() for kind, lines in found.items()}


def _open_land_from_gaps(land, reach, width):
    open_land = _OpenLand()
    grown = _grow(land, reach)
    # Growing then shrinking the parcels fills the gaps between them but not the land outside.
    filled = _grow(grown, -reach)
    outlines = [QgsGeometry.fromPolygonXY([part.asPolygon()[0]]) for part in _parts(grown)]
    outer = QgsGeometry.unaryUnion([_boundary(outline) for outline in outlines]) if outlines else QgsGeometry()
    for part in _parts(_drop_narrow(_minus(grown, land), width)):
        if part.distance(outer) > TOLERANCE:
            open_land.add(part, ENCLOSED)
            continue
        between = _drop_narrow(_overlap(part, filled), width)
        open_land.add(between, ROAD)
        open_land.add(_minus(part, between), EDGE)
    return open_land


def _open_land_from_roads(land, roads, reach, width):
    open_land = _OpenLand()
    near = QgsGeometry.unaryUnion([road.buffer(reach, SEGMENTS) for road in roads])
    road_index = QgsSpatialIndex()
    for number, road in enumerate(roads):
        feature = QgsFeature(number)
        feature.setGeometry(road)
        road_index.addFeature(feature)
    for part in _parts(_drop_narrow(_minus(polygons_only(near), land), width)):
        box = part.boundingBox()
        box.grow(TOLERANCE)
        if any(part.distance(roads[number]) <= TOLERANCE for number in road_index.intersects(box)):
            open_land.add(part, ROAD)
    return open_land, road_index


def _crossed(polygon, roads, road_index, width):
    """True if a road runs through the polygon, not just along or slightly over its edge."""
    inside = polygon.buffer(-max(width / 2, TOLERANCE), 2)
    if inside.isNull() or inside.isEmpty():
        return False
    return any(inside.intersects(roads[number]) for number in road_index.intersects(inside.boundingBox()))


def check_access(parcels, roads=None, reach=20.0, width=3.0, progress=None, cancelled=None):
    """Judge each parcel. Returns a list of (answer, note, frontage in metres).

    parcels: polygon geometries. roads: None to use the gaps between parcels, or
    a list of line or polygon geometries. reach: how far to look for a road.
    width: narrowest gap and shortest frontage that count as access. Gaps under
    10 cm never count.
    """
    if reach <= 0 or width < 0 or width > reach:
        raise ValueError("The narrowest access must be between 0 and the search distance.")

    def step(percent):
        if cancelled is not None and cancelled():
            raise Cancelled()
        if progress is not None:
            progress(percent)

    # Gaps thinner than this are rounding errors, not land.
    width = max(width, 2 * TOLERANCE)

    step(0)
    shapes = [polygons_only(parcel) for parcel in parcels]
    usable = [shape for shape in shapes if not shape.isEmpty()]
    if not usable:
        return [(CHECK, NOTES["empty"], 0.0)] * len(shapes)
    land = polygons_only(QgsGeometry.unaryUnion(usable))
    step(10)
    with_roads = roads is not None
    road_index = None
    if with_roads:
        roads = [road for road in roads if not road.isNull() and not road.isEmpty()]
        if roads:
            open_land, road_index = _open_land_from_roads(land, roads, reach, width)
        else:
            open_land = _OpenLand()
    else:
        open_land = _open_land_from_gaps(land, reach, width)
    step(40)

    # A corner that only touches open land measures about twice the tolerance.
    needed = max(width, 4 * TOLERANCE)
    results = []
    for number, shape in enumerate(shapes):
        if number % 50 == 0:
            step(40 + 60 * number / len(shapes))
        if shape.isEmpty():
            results.append((CHECK, NOTES["empty"], 0.0))
            continue
        frontage = open_land.frontage(shape)
        longest = max(frontage, key=frontage.get) if frontage else None
        if frontage.get(ROAD, 0) >= needed:
            results.append((YES, NOTES[YES, with_roads], frontage[ROAD]))
        elif road_index is not None and _crossed(shape, roads, road_index, width):
            results.append((YES, NOTES["crossed"], frontage.get(ROAD, 0.0)))
        elif longest in (EDGE, ENCLOSED) and frontage[longest] >= needed:
            results.append((CHECK, NOTES[longest], frontage[longest]))
        else:
            results.append((NO, NOTES[NO, with_roads], max(frontage.values(), default=0.0)))
    step(100)
    return results
