# Access Checker

A QGIS plugin that finds parcels with no road access, also called locked or
landlocked parcels.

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

`Check` appears when the parcels alone cannot give the answer. The parcel opens
only onto land at the edge of the layer, or onto a gap closed in on all sides,
which may be a plot missing from the layer.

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
