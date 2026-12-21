"""Bounded, continuous river corridors and inferred road crossing decks.

Widths are estimates from cadastral cross-sections, not surveyed banks. Build
profiles BEFORE tile clipping; tile boundaries must never become river ends.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from hashlib import sha256
import math

from shapely import make_valid, STRtree
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import linemerge, unary_union

from src.geodata.water_features import is_watercourse, water_width, parcel_width_estimator

VERSION = 'river-corridor.v2'
PROFILE_STEP = 8.0
PROFILE_RADIUS = 64.0
MAX_VERTICES = 20_000
MAX_PROFILES = 4096


def _lines(geometry):
    if geometry.get('type') == 'LineString':
        return [geometry.get('coordinates') or []]
    if geometry.get('type') == 'MultiLineString':
        return geometry.get('coordinates') or []
    return []


def _parts(geometry, kind):
    if geometry.geom_type == kind:
        return [geometry]
    return [part for child in getattr(geometry, 'geoms', []) for part in _parts(child, kind)]


def _point(point):
    return [round(point[0], 4), round(point[1], 4)]


def _weighted_median(values):
    values = sorted(values)
    target = sum(weight for _, weight in values) / 2
    for value, weight in values:
        target -= weight
        if target <= 0:
            return value
    return values[-1][0]


@dataclass
class River:
    key: str
    axis: LineString
    stations: list
    points: list
    sides: list
    widths: list
    width_sources: set
    footprint: object


def build_rivers(features, parcels, project, bounds, default_width=6):
    """Deterministic stations and local filtering, independent of request edges."""
    estimate = parcel_width_estimator(parcels, project)
    groups = {}
    count = 0
    limited = False
    for feature in features:
        if not is_watercourse(feature):
            continue
        width, source = water_width(feature, default_width)
        props = {str(k).lower(): v for k, v in (feature.get('properties') or {}).items()}
        identity = props.get('river_cd') or props.get('name') or props.get('vecto_name') or feature.get('id', '')
        key = (str(identity), width, source)
        for raw in _lines(feature.get('geometry') or {}):
            if len(raw) < 2:
                continue
            if count + len(raw) > MAX_VERTICES:
                limited = True
                continue
            count += len(raw)
            try:
                line = LineString([project(*p[:2]) for p in raw])
                if line.is_valid and line.length > .01:
                    groups.setdefault(key, []).append(line)
            except (TypeError, ValueError):
                continue
    result = []
    profile_count = 0
    extent = box(*bounds)
    for (identity, width, source), lines in sorted(groups.items()):
        merged = unary_union(lines)
        if merged.geom_type != 'LineString':
            merged = linemerge(merged)
        for axis in _parts(merged, 'LineString'):
            coords = list(axis.coords)
            if coords[0] > coords[-1]:
                coords.reverse()
                axis = LineString(coords)
            cumulative = [0.0]
            for a, b in zip(coords, coords[1:]):
                cumulative.append(cumulative[-1] + math.dist(a, b))
            for section in _parts(axis.intersection(extent), 'LineString'):
                lo, hi = sorted((axis.project(Point(section.coords[0])), axis.project(Point(section.coords[-1]))))
                # Include original bends and aligned stations; no per-tile resampling.
                start, end = lo, hi
                values = {start,end}
                for i in range(max(1,bisect_left(cumulative,start)),min(len(coords),bisect_right(cumulative,end)+1)):
                    a,b = coords[i-1],coords[i]
                    s0,s1 = cumulative[i-1],cumulative[i]
                    component = 0 if abs(b[0]-a[0])>=abs(b[1]-a[1]) else 1
                    delta = b[component]-a[component]
                    if abs(delta)<1e-8:
                        continue
                    fractions=(max(0,(start-s0)/(s1-s0)),min(1,(end-s0)/(s1-s0)))
                    lower,upper = sorted(a[component]+delta*f for f in fractions)
                    # World-aligned stations stay identical when a neighbouring
                    # WFS window includes an additional upstream source feature.
                    for grid in range(math.ceil(lower/PROFILE_STEP),math.floor(upper/PROFILE_STEP)+1):
                        s=s0+(s1-s0)*(grid*PROFILE_STEP-a[component])/delta
                        if start<s<end:
                            values.add(s)
                    if start<s0<end:
                        values.add(s0)
                    if len(values)+profile_count>MAX_PROFILES:
                        break
                if profile_count + len(values) > MAX_PROFILES:
                    limited = True
                    continue
                stations = sorted(values)
                points = [tuple(axis.interpolate(s).coords[0]) for s in stations]
                measured = []
                normals = []
                for s, p in zip(stations, points):
                    a = axis.interpolate(max(0, s-.25))
                    b = axis.interpolate(min(axis.length, s+.25))
                    dx, dz = b.x-a.x, b.y-a.y
                    distance = math.hypot(dx, dz)
                    if distance < 1e-8:
                        normals.append(normals[-1] if normals else (0,1))
                        measured.append(None)
                        continue
                    normals.append((-dz/distance, dx/distance))
                    value, provenance = estimate((a.x,a.y), (b.x,b.y), width)
                    measured.append(value if provenance == 'parcel-cross-section-estimate' else None)
                widths, sources = [], set()
                for i, s in enumerate(stations):
                    if source == 'source-attribute':
                        widths.append(width)
                        sources.add(source)
                        continue
                    # Missing/short cadastral crossings (often road parcels) must
                    # not reduce a broad river to the six-metre fallback ribbon.
                    candidates = [(measured[j], max(.001, 1-abs(stations[j]-s)/PROFILE_RADIUS))
                                  for j in range(bisect_left(stations, s-PROFILE_RADIUS), bisect_right(stations, s+PROFILE_RADIUS))
                                  if measured[j] is not None]
                    widths.append(_weighted_median(candidates) if candidates else width)
                    sources.add('parcel-profile-interpolation' if candidates else 'estimated-centerline-width')
                # A positive spatial average removes abrupt median transitions.
                smoothed = []
                for i, s in enumerate(stations):
                    candidates = [(widths[j], max(.001, 1-abs(stations[j]-s)/16))
                                  for j in range(bisect_left(stations, s-16), bisect_right(stations, s+16))]
                    smoothed.append(sum(v*w for v,w in candidates)/sum(w for _,w in candidates))
                sides = []
                for p, normal, value in zip(points, normals, smoothed):
                    sides.append(((p[0]+normal[0]*value/2,p[1]+normal[1]*value/2),
                                  (p[0]-normal[0]*value/2,p[1]-normal[1]*value/2)))
                if len(sides) < 2:
                    continue
                footprint = make_valid(Polygon([p[0] for p in sides] + [p[1] for p in reversed(sides)]))
                key = sha256((identity + axis.wkb_hex).encode()).hexdigest()[:20]
                result.append(River(key, axis, stations, points, sides, smoothed, sources, footprint))
                profile_count += len(stations)
    return result, limited


def river_triangles(rivers, bounds):
    """Clip strips, carrying each vertex's river-axis height sample with it."""
    extent = box(*bounds)
    triangles, samples, sources = [], [], set()
    for river in rivers:
        if not river.footprint.intersects(extent):
            continue
        sources.update(river.width_sources)
        for i in range(1, len(river.points)):
            a, b = river.points[i-1], river.points[i]
            la, ra = river.sides[i-1]
            lb, rb = river.sides[i]
            # Two triangles also handle a concave bend without filling its bay.
            for raw in ((la,ra,rb), (la,rb,lb)):
                if (max(p[0] for p in raw)<bounds[0] or min(p[0] for p in raw)>bounds[2]
                    or max(p[1] for p in raw)<bounds[1] or min(p[1] for p in raw)>bounds[3]):
                    continue
                clipped = Polygon(raw).intersection(extent)
                for polygon in _parts(clipped, 'Polygon'):
                    vertices = list(polygon.exterior.coords)[:-1]
                    for j in range(1,len(vertices)-1):
                        tri = [vertices[0], vertices[j], vertices[j+1]]
                        if Polygon(tri).area < 1e-8:
                            continue
                        # Orthogonal projection onto the original span: all
                        # cross-section vertices share a level, including seams.
                        dx,dz = b[0]-a[0],b[1]-a[1]
                        length2 = dx*dx+dz*dz
                        centers = []
                        for x,z in tri:
                            t = min(1,max(0,((x-a[0])*dx+(z-a[1])*dz)/length2))
                            centers.append(_point((a[0]+t*dx,a[1]+t*dz)))
                        triangles.append([_point(p) for p in tri])
                        samples.append(centers)
    return triangles, samples, sorted(sources)


def bridge_decks(features, rivers, project, bounds):
    """Crossing candidates only: no surveyed bridge inventory or collision."""
    extent = box(*bounds)
    tree = STRtree([r.axis for r in rivers])
    decks, seen = [], set()
    count = 0
    limited = False
    for feature in features:
        props = {str(k).lower(): str(v).lower() for k,v in (feature.get('properties') or {}).items() if v is not None}
        if props.get('tunnel') in {'yes','true','1'} or props.get('route') == 'ferry' or props.get('ford') in {'yes','true','1'}:
            continue
        width, width_source = water_width(feature, 6)
        width = min(32, max(2, width))
        for raw in _lines(feature.get('geometry') or {}):
            if len(raw) < 2:
                continue
            if count + len(raw) > MAX_VERTICES:
                limited = True
                continue
            count += len(raw)
            road = LineString([project(*p[:2]) for p in raw])
            if not road.is_valid or road.length < 1:
                continue
            for ri in tree.query(road, predicate='intersects'):
                river = rivers[ri]
                for crossing in _parts(road.intersection(river.axis), 'Point'):
                    s = road.project(crossing)
                    a,b = road.interpolate(max(0,s-1)),road.interpolate(min(road.length,s+1))
                    dx,dz = b.x-a.x,b.y-a.y
                    length = math.hypot(dx,dz)
                    if length < .01:
                        continue
                    ux,uz = dx/length,dz/length
                    rs = river.axis.project(crossing)
                    c,d = river.axis.interpolate(max(0,rs-1)),river.axis.interpolate(min(river.axis.length,rs+1))
                    cross_angle = abs(ux*(d.y-c.y)-uz*(d.x-c.x))/max(.01,c.distance(d))
                    if cross_angle < .2:
                        continue  # near-parallel/tangent lines do not prove a crossing
                    section = LineString([(crossing.x-256*ux,crossing.y-256*uz),(crossing.x+256*ux,crossing.y+256*uz)])
                    for wet in _parts(section.intersection(river.footprint), 'LineString'):
                        if wet.distance(crossing) > .01 or wet.length < 2 or wet.length > 240:
                            continue
                        ends = list(wet.coords)
                        a,b = ends[0],ends[-1]
                        # Require source road on both sides of the river axis.
                        # Short network links may end within the banks, so the
                        # deck extent follows the inferred water corridor.
                        if s < .5 or road.length-s < .5:
                            continue
                        vx,vz = b[0]-a[0],b[1]-a[1]
                        span = math.hypot(vx,vz)
                        ux,uz = vx/span,vz/span
                        start=(a[0]-2*ux,a[1]-2*uz)
                        end=(b[0]+2*ux,b[1]+2*uz)
                        nx,nz = -uz*width/2,ux*width/2
                        corners=[(start[0]+nx,start[1]+nz),(start[0]-nx,start[1]-nz),
                                 (end[0]-nx,end[1]-nz),(end[0]+nx,end[1]+nz)]
                        if not Polygon(corners).intersects(extent):
                            continue
                        identity=tuple(sorted((tuple(_point(start)),tuple(_point(end)))))
                        if identity in seen:
                            continue
                        seen.add(identity)
                        decks.append({'id':sha256(repr(identity).encode()).hexdigest()[:20],
                            'corners':[_point(p) for p in corners], 'abutments':[_point(start),_point(end)],
                            'waterPoint':_point((crossing.x,crossing.y)), 'width':width,
                            'widthSource':'source-attribute' if width_source=='source-attribute' else 'estimated-road-width',
                            'roadId':str(feature.get('id','')), 'riverId':river.key,
                            'classification':'inferred-road-water-crossing'})
                        if len(decks)>=512:
                            return decks, True
    return decks, limited
