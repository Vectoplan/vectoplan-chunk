"""Water semantics: flood hazard extents and ordinary parcels are not water.

The German flood layer also publishes Watercourse/Rwseggeom river axes. Widths
without survey attributes are explicitly estimates, never parcel ownership.
"""
from __future__ import annotations

import math
from collections.abc import Mapping


def _properties(feature):
    raw = feature.get('properties') or {}
    return {str(k).lower(): str(v).strip().lower() for k, v in raw.items() if v is not None} if isinstance(raw, Mapping) else {}


def is_watercourse(feature):
    geometry = feature.get('geometry') or {}
    if geometry.get('type') not in {'LineString', 'MultiLineString'}:
        return False
    p = _properties(feature)
    return (p.get('template') in {'watercourse', 'rwseggeom'}
            or p.get('waterway') in {'river', 'stream', 'canal', 'ditch', 'drain'}
            or p.get('bezeich') in {'ax_fliessgewaesser', 'ax_gewaesserachse'})


def is_water_area(feature):
    geometry = feature.get('geometry') or {}
    if geometry.get('type') not in {'Polygon', 'MultiPolygon'}:
        return False
    p = _properties(feature)
    return (p.get('natural') == 'water'
            or p.get('bezeich') in {'ax_fliessgewaesser', 'ax_stehendesgewaesser', 'ax_hafenbecken'}
            or p.get('nutzung') in {'fliessgewaesser', 'fließgewässer', 'stehendes gewässer', 'wasserflaeche', 'wasserfläche'})


def water_width(feature, default):
    p = _properties(feature)
    for key in ('width_m', 'width', 'breite_m', 'breite'):
        try:
            value = float(p.get(key, '').removesuffix(' m').replace(',', '.'))
            if math.isfinite(value) and 0 < value <= 256:
                return value, 'source-attribute'
        except ValueError:
            pass
    return default, 'estimated-centerline-width'


def parcel_width_estimator(features, project):
    """Estimate a corridor from banks around an authoritative river axis.

    This does not classify/fill a whole parcel. Only the cross-section containing
    the river midpoint is used; ownership boundaries are explicitly estimates.
    Work is bounded to 20,000 projected vertices and 128 m total corridor width.
    """
    from shapely.geometry import Polygon, Point, LineString
    from shapely import make_valid, STRtree
    polygons, vertex_count = [], 0
    for feature in features:
        geometry = feature.get('geometry') or {}
        raw = geometry.get('coordinates') or []
        groups = [raw] if geometry.get('type') == 'Polygon' else raw if geometry.get('type') == 'MultiPolygon' else []
        for rings in groups:
            count = sum(len(ring) for ring in rings)
            if not rings or vertex_count + count > 20_000:
                continue
            vertex_count += count
            try:
                projected = [[project(*p[:2]) for p in ring] for ring in rings]
                polygon = make_valid(Polygon(projected[0], projected[1:]))
                if not polygon.is_empty:
                    polygons.append(polygon)
            except (ValueError, TypeError):
                continue
    tree = STRtree(polygons)

    def estimate(start, end, default):
        dx, dz = end[0]-start[0], end[1]-start[1]
        distance = math.hypot(dx, dz)
        if distance < 1e-6:
            return default, 'estimated-centerline-width'
        nx, nz = -dz/distance, dx/distance
        x, z = (start[0]+end[0])/2, (start[1]+end[1])/2
        point = Point(x, z)
        cross = LineString([(x-64*nx,z-64*nz),(x+64*nx,z+64*nz)])
        for index in tree.query(point, predicate='within'):
            cut = cross.intersection(polygons[index])
            sections = [cut] if cut.geom_type == 'LineString' else list(getattr(cut, 'geoms', []))
            for section in sections:
                if section.geom_type != 'LineString' or section.distance(point) > 1e-6:
                    continue
                ends = list(section.coords)
                a = math.hypot(ends[0][0]-x, ends[0][1]-z)
                b = math.hypot(ends[-1][0]-x, ends[-1][1]-z)
                # An axis on/very near a parcel boundary proves no usable bank.
                if min(a, b) < .5 or max(a, b) >= 63.99:
                    continue
                return max(.5, 2*min(a,b)), 'parcel-cross-section-estimate'
        return default, 'estimated-centerline-width'
    return estimate


def water_area_triangles(feature, project, bounds):
    """Clip and triangulate surveyed water polygons, preserving all islands."""
    from shapely import constrained_delaunay_triangles, make_valid
    from shapely.geometry import shape, box
    from shapely.ops import transform

    source = shape(feature['geometry'])
    # Shapely may call the transform once with coordinate arrays.
    def convert(x, z, *unused):
        if hasattr(x, '__iter__'):
            points = [project(a, b) for a, b in zip(x, z)]
            return [p[0] for p in points], [p[1] for p in points]
        return project(x, z)
    local = make_valid(transform(convert, source)).intersection(box(*bounds))
    triangles = constrained_delaunay_triangles(local)
    return [[[round(x, 4), round(z, 4)] for x, z in list(t.exterior.coords)[:3]]
            for t in triangles.geoms if t.area > 1e-8]
