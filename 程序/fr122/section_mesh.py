"""生成与钢板轮廓贴合的四边形网格。"""

from dataclasses import dataclass
from math import ceil

import numpy as np
from shapely import (STRtree, constrained_delaunay_triangles, distance, get_parts,
                     orient_polygons, points as points_geometry, polygonize, segmentize, union_all)
from shapely.geometry import LineString, Polygon, box


LEVELS = (
    (0.120, 0, "贴体网格 · 标准"),
    (0.060, 0, "贴体网格 · 加密"),
    (0.060, 1, "贴体网格 · 全域二分"),
)
HALF = box(0, -1, 16, 18)
SNAP = 1e-8


def quad_mesh(domain, spacing):
    """Split each constrained triangle into three conforming convex quads."""
    polygon = domain if spacing is None else segmentize(domain, spacing)
    triangles = get_parts(constrained_delaunay_triangles(polygon))
    vertices = {}
    coords = []
    quads = []

    def vertex(point):
        key = tuple(np.round(point, decimals=11))
        if key not in vertices:
            vertices[key] = len(coords)
            coords.append(point)
        return vertices[key]

    for triangle in triangles:
        p = np.asarray(triangle.exterior.coords)[:3]
        a, b = p[1] - p[0], p[2] - p[0]
        if a[0] * b[1] - a[1] * b[0] < 0:
            p = p[[0, 2, 1]]
        indices = [vertex(point) for point in p]
        mid = [vertex((p[i] + p[(i + 1) % 3]) / 2) for i in range(3)]
        center = vertex(p.mean(axis=0))
        for i in range(3):
            quads.append((indices[i], mid[i], center, mid[i - 1]))
    if not np.isclose(sum(t.area for t in triangles), domain.area, rtol=1e-10):
        raise ValueError("The constrained triangulation does not cover the section.")
    return np.asarray(coords), np.asarray(quads, dtype=np.int32)


def refine_quads(points, quads):
    """Bisect in both reference directions while preserving shared edges."""
    vertices = list(points)
    registered = {}
    children = []
    for corners in quads:
        mid = []
        for a, b in zip(corners, np.roll(corners, -1)):
            edge = (min(a, b), max(a, b))
            if edge not in registered:
                registered[edge] = len(vertices)
                vertices.append((points[a] + points[b])/2)
            mid.append(registered[edge])
        center = len(vertices)
        vertices.append(points[corners].mean(axis=0))
        for i, corner in enumerate(corners):
            children.append((corner, mid[i], center, mid[i-1]))
    return np.asarray(vertices), np.asarray(children, dtype=np.int32)


@dataclass(frozen=True)
class Strip:
    start: np.ndarray
    stop: np.ndarray
    parent: int
    radial: bool = False

    @property
    def polygon(self):
        return Polygon([*self.start, *self.stop[::-1]])

    def rib(self, position):
        return (1 - position) * self.start + position * self.stop


def source_strips(parts):
    """Expose the original plates as two-rail strips, including the bilge arc chords."""
    for parent, part in enumerate(parts):
        raw = np.asarray(part.exterior.coords)[:-1]
        if len(raw) > 4:
            rail_a, rail_b = np.split(raw, 2)
            sections = np.stack((rail_a, rail_b[::-1]), axis=1)
            for start, stop in zip(sections[:-1], sections[1:]):
                yield Strip(start, stop, parent, radial=True)
            continue
        part = part.intersection(HALF)
        if part.area == 0:
            continue
        corners = np.asarray(part.exterior.coords)[:-1]
        assert len(corners) == 4
        short_edge = np.argmin(np.linalg.norm(np.roll(corners, -1, axis=0) - corners, axis=1))
        corners = np.roll(corners, -short_edge, axis=0)
        yield Strip(corners[:2], corners[[3, 2]], parent)


def reserve_clear_intervals(strip, overlaps):
    """Reserve a short patch around each welded intersection or end joint."""
    start, stop = strip.start.mean(axis=0), strip.stop.mean(axis=0)
    direction = stop - start
    length = np.linalg.norm(direction)
    pad = min(0.005, 0.1 * length) / length
    blocked = []
    for other in overlaps:
        cut = strip.polygon.intersection(other)
        if cut.is_empty:
            continue
        lo_y, lo_z, hi_y, hi_z = cut.bounds
        xy = np.array([[lo_y, lo_z], [lo_y, hi_z], [hi_y, lo_z], [hi_y, hi_z]])
        s = (xy - start) @ direction / length**2
        blocked.append((max(0., s.min()-pad), min(1., s.max()+pad)))
    cursor = 0.
    for lo, hi in sorted([*blocked, (1., 1.)]):
        if (lo-cursor)*length > 0.002:
            yield cursor, lo
        cursor = max(cursor, hi)


def extended_rib(coords):
    a, b = coords
    tangent = (b - a) / np.linalg.norm(b - a)
    return LineString([a - 0.0008*tangent, b + 0.0008*tangent])


def decompose_section(parts, domain):
    index = STRtree(parts)
    cores = []
    portals = []
    for strip in source_strips(parts):
        neighbours = (parts[i] for i in index.query(strip.polygon, predicate="intersects") if i != strip.parent)
        for lo, hi in reserve_clear_intervals(strip, neighbours):
            start, stop = strip.rib(lo), strip.rib(hi)
            cores.append(Strip(start, stop, strip.parent, strip.radial))
            if lo > 0:
                portals.append(extended_rib(start))
            elif strip.radial:
                portals.append(LineString(np.round(start, 6)))
            if hi < 1:
                portals.append(extended_rib(stop))
            elif strip.radial:
                portals.append(LineString(np.round(stop, 6)))
    outline = union_all([domain.boundary, *portals], grid_size=SNAP)
    regions = [region for region in get_parts(polygonize(get_parts(outline)))
               if domain.covers(region.representative_point())]
    if abs(sum(region.area for region in regions)-domain.area) > 1e-6:
        raise ValueError("The block partition does not cover the Fr122 section.")
    footprints = [core.polygon for core in cores]
    core_index = STRtree(footprints)
    blocks, junctions = [], []
    for region in regions:
        corners = np.asarray(orient_polygons(region).exterior.coords)[:-1]
        choices = core_index.query(region.representative_point(), predicate="intersects")
        if len(corners) == 4 and len(choices) == 1:
            core = cores[choices[0]]
            if np.isclose(region.area, footprints[choices[0]].area, rtol=0.002, atol=1e-9):
                edge_centers = (corners + np.roll(corners, -1, axis=0))/2
                pos = np.argmin(np.linalg.norm(edge_centers-core.start.mean(axis=0), axis=1))
                blocks.append((np.roll(corners, -(pos+1), axis=0), core.radial))
                continue
        junctions.append(region)
    return domain, blocks, junctions


def mapped_block(corners, spacing):
    """Use two thickness elements so the block ends match bisected junction edges."""
    length = max(np.linalg.norm(corners[1]-corners[0]), np.linalg.norm(corners[2]-corners[3]))
    count = max(2, ceil(length/spacing))
    low = np.linspace(corners[0], corners[1], count+1)
    high = np.linspace(corners[3], corners[2], count+1)
    rows = np.stack((low, (low+high)/2, high))
    i = np.arange(count)
    quads = np.concatenate([np.column_stack((i+k, i+k+1, i+k+count+2, i+k+count+1))
                            for k in (0, count+1)])
    return rows.reshape(-1, 2), quads


def mesh_from_blocks(decomposition, spacing, refinements=0):
    domain, blocks, junctions = decomposition
    registry = {}
    vertices, cells, kinds = [], [], []

    def add(local_points, quads, kind):
        lookup = []
        for point in local_points:
            key = tuple(np.round(point, 8))
            if key not in registry:
                registry[key] = len(vertices)
                vertices.append(point)
            lookup.append(registry[key])
        cells.append(np.asarray(lookup)[quads])
        kinds.extend([kind]*len(quads))

    for corners, radial in blocks:
        add(*mapped_block(corners, spacing), 1 if radial else 0)
    for region in junctions:
        add(*quad_mesh(region, None), 2)
    vertices = np.asarray(vertices)
    cells = np.concatenate(cells).astype(np.int32)
    kinds = np.asarray(kinds, dtype=np.uint8)
    for _ in range(refinements):
        vertices, cells = refine_quads(vertices, cells)
        kinds = np.repeat(kinds, 4)
    validate_mesh(domain, vertices, cells)
    return vertices, cells, kinds


def validate_mesh(domain, vertices, quads):
    sides = np.sort(np.stack((quads, np.roll(quads, -1, axis=1)), axis=-1).reshape(-1, 2), axis=1)
    edges, counts = np.unique(sides, axis=0, return_counts=True)
    if counts.max() > 2:
        raise ValueError("Quadrilaterals overlap or share a non-manifold edge.")
    boundary_edges = vertices[edges[counts == 1]].mean(axis=1)
    gap = np.max(distance(points_geometry(boundary_edges), domain.boundary))
    if gap > 1e-6:
        raise ValueError(f"Unmatched internal block edge (distance {gap:g} m from boundary).")
    corners = vertices[quads]
    tangent = np.roll(corners, -1, axis=1) - corners
    edge_cross = (tangent[..., 0]*np.roll(tangent[..., 1], -1, axis=1)
                  - tangent[..., 1]*np.roll(tangent[..., 0], -1, axis=1))
    if np.min(edge_cross) <= 0:
        raise ValueError("A mapped quadrilateral has a non-positive corner Jacobian.")
    local = corners - corners[:, :1]
    areas = (local[..., 0]*np.roll(local[..., 1], -1, axis=1)
             - local[..., 1]*np.roll(local[..., 0], -1, axis=1)).sum(axis=1)/2
    if abs(sum(areas)-domain.area) > 1e-6:
        raise ValueError("The quadrilateral areas do not match the steel domain.")
