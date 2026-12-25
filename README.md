# Access Checker

A QGIS plugin, made in Zambia, that finds parcels with no road access, also
called locked or landlocked parcels. It is built for surveyors, planners and
councils in Zambia, and works with parcel layers from anywhere.

It also measures the road reserve in front of each parcel and can draw a road
reserve from road centre lines.

![Made-up parcels: locked ones in red, parcels with access in green, and the road reserve in grey](docs/road-reserve-example.png)

*Example with made-up parcels: red has no access, green has access, and grey is the road reserve.*

## Background

Access Checker grew out of practical work in Zambia. The original version was
used in the land titling programme to find parcels without access, mostly in
unplanned settlements. Homes in these areas were often built before any roads
were laid out, so a parcel can end up completely enclosed by its neighbours.
Finding those parcels early helps planners and surveyors see where access still
needs to be provided.

## Install

*Plugins → Manage and Install Plugins → Install from ZIP*. QGIS 3.22 or newer is
needed. No extra Python packages are needed.

## Usage

Open it with its toolbar button, from *Vector → Access Checker*, or from the
Processing Toolbox.

1. Choose the parcel layer.
2. Choose a road layer (lines or polygons), or leave it empty to treat the gaps
   between parcels as roads.
3. Run it. The result is a coloured copy of the parcels. Your own layers are
   never changed.

| Column | Meaning |
|---|---|
| `access` | `Yes`, `No` or `Check` |
| `acc_note` | The reason |
| `front_m` | Length of the boundary on open land, in metres |
| `road_m` | Width of the road reserve in front of the parcel, in metres |
| `road_note` | Whether the road reserve has at least the advised width |
| `rsv_in_m` | How far the parcel reaches into the reserve drawn from the centre lines, in metres |
| `rsv_note` | A note on parcels that reach into it |

`Check` appears when the parcels alone cannot give the answer. The parcel opens
only onto land at the edge of the layer, or onto a gap closed in on all sides,
which may be a plot missing from the layer.

## Road reserve width

It is advised to have roads that are at least 12 m wide. The plugin measures the
gap between facing parcels, straight across, every few metres along the frontage
and gives the narrowest width it finds. Narrower road reserves get this note:

> Road reserve is 8.5 m wide. It is advised to have roads that are at least 12 m wide.

You can change the 12 m under *Road reserve width*. The note does not change the
access answer. `road_m` is empty when no parcel lies on the other side within
twice the search distance. The width is that of the drawn gap, not of the road
surface.

### From road centre lines

If the road layer has lines, the plugin takes them to be road centre lines and
draws a road reserve around them as a new layer. *Road reserve width* is the
total width, so 12 m gives 6 m on each side. Parcels that reach into the reserve
are marked with the distance. This needs the stricter check.

## Two methods

* **Stricter check** (default): needs a gap and a frontage of a set width, can use
  a road layer, and marks doubtful parcels `Check`.
* **Original method**: buffers all parcels by the search distance, cuts the
  parcels out, and gives access to every parcel that touches what is left, even
  at one point. Everything else is locked. The outer edge counts as access. It
  uses no road layer and leaves `front_m` empty. The distance is in the layer's
  own units, so use a layer in metres.

A parcel that touches no open land but lies under parcels that do is left out of
the original method's locked parcels and marked `Check`.

## Settings

* **Search distance** (20 m): with a road layer, how far a parcel may be from the
  road line. Without one, gaps up to twice this distance are taken to be roads.
* **Narrowest access** (3 m): narrower gaps and shorter frontages do not count.
  This also hides small drawing errors between parcels. At 0, any gap of 10 cm or
  more counts.

Layers in degrees are measured in their UTM zone.

## Limits

* The result is only as good as the drawing. It does not prove a legal right of way.
* Overlapping parcels hide gaps. Remove a parent parcel that lies under its
  subdivisions before you run the check.
* If a road line is drawn on top of parcels instead of in the gap between them,
  parcels across the gap can be marked `No`.
* Without a road layer, a park or other open space between parcels looks like a road.

## Author and contact

**Kenneth Nondo**, Zambia

* Email: kennethnondo@gmail.com
* Phone: +260 978 848 337
* Issues and suggestions: https://github.com/keinny/Qgis-model-access-checker/issues

## License

Copyright © 2026 Kenneth Nondo. This program is free software. You can
redistribute it and/or modify it under the terms of the GNU General Public
License as published by the Free Software Foundation, either version 2 of the
License or (at your option) any later version. See `LICENSE`.
