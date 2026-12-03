"""A deliberately small geometry model: points, lines and single-ring polygons.

Vertices are integer grid units (see ``word``). Parsing accepts GeoJSON and WKT text and
returns None for anything it cannot represent: out of the domain, polygons with holes,
multi-part geometries. A parser that says "not mine" is what lets the output proxy stay
conservative.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from spatialskel.word import quantise, to_float

Vertex = tuple[int, int]

KINDS = ("point", "line", "polygon")
_NUM = r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?"
_PAIR = rf"{_NUM}\s+{_NUM}"
_PAIRS = rf"{_PAIR}(?:\s*,\s*{_PAIR})*"
_WKT_POINT = re.compile(rf"^POINT\s*\(\s*({_PAIR})\s*\)$", re.IGNORECASE)
_WKT_LINE = re.compile(rf"^LINESTRING\s*\(\s*({_PAIRS})\s*\)$", re.IGNORECASE)
_WKT_POLYGON = re.compile(rf"^POLYGON\s*\(\s*\(\s*({_PAIRS})\s*\)\s*\)$", re.IGNORECASE)
_SRID_PREFIX = re.compile(r"^SRID=\d+;", re.IGNORECASE)


def digest(payload: bytes) -> str:
    """Four hex characters: a short integrity tag, not a security feature."""
    return hashlib.blake2b(payload, digest_size=2).hexdigest()


@dataclass(frozen=True)
class Feature:
    fid: str
    kind: str
    vertices: tuple[Vertex, ...]

    @property
    def tag(self) -> str:
        body = self.kind + ";" + ";".join(f"{x},{y}" for x, y in self.vertices)
        return digest(body.encode("utf-8"))

    def floats(self) -> list[tuple[float, float]]:
        return [(to_float(x), to_float(y)) for x, y in self.vertices]


@dataclass(frozen=True)
class Document:
    features: tuple[Feature, ...]

    @property
    def tag(self) -> str:
        return digest("|".join(f.fid + f.tag for f in self.features).encode("utf-8"))

    def get(self, fid: str) -> Feature | None:
        for feature in self.features:
            if feature.fid == fid:
                return feature
        return None


def _quantise_all(points: list[tuple[float, float]]) -> tuple[Vertex, ...] | None:
    out: list[Vertex] = []
    for x, y in points:
        qx, qy = quantise(x), quantise(y)
        if qx is None or qy is None:
            return None
        out.append((qx, qy))
    return tuple(out)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _json_points(raw: object) -> list[tuple[float, float]] | None:
    if not isinstance(raw, list):
        return None
    points = []
    for item in raw:
        if not (isinstance(item, list) and len(item) >= 2):
            return None
        if not (_is_number(item[0]) and _is_number(item[1])):
            return None
        points.append((float(item[0]), float(item[1])))
    return points


def _build(fid: str, kind: str, points: list[tuple[float, float]] | None) -> Feature | None:
    if points is None:
        return None
    vertices = _quantise_all(points)
    if vertices is None:
        return None
    minimum = {"point": 1, "line": 2, "polygon": 4}[kind]
    if len(vertices) < minimum:
        return None
    if kind == "polygon" and vertices[0] != vertices[-1]:
        return None
    return Feature(fid, kind, vertices)


def feature_from_geometry(fid: str, geometry: object) -> Feature | None:
    """Build a Feature from a parsed GeoJSON geometry mapping, or None."""
    if not isinstance(geometry, dict):
        return None
    coords = geometry.get("coordinates")
    match geometry.get("type"):
        case "Point":
            return _build(fid, "point", _json_points([coords]))
        case "LineString":
            return _build(fid, "line", _json_points(coords))
        case "Polygon":
            if not (isinstance(coords, list) and len(coords) == 1):
                return None  # holes are outside this example
            return _build(fid, "polygon", _json_points(coords[0]))
        case _:
            return None


def _wkt_points(body: str) -> list[tuple[float, float]]:
    numbers = [float(n) for n in re.findall(_NUM, body)]
    return list(zip(numbers[0::2], numbers[1::2]))


def feature_from_wkt(fid: str, text: str) -> Feature | None:
    body = _SRID_PREFIX.sub("", text.strip())
    if (m := _WKT_POINT.match(body)) is not None:
        return _build(fid, "point", _wkt_points(m.group(1)))
    if (m := _WKT_LINE.match(body)) is not None:
        return _build(fid, "line", _wkt_points(m.group(1)))
    if (m := _WKT_POLYGON.match(body)) is not None:
        return _build(fid, "polygon", _wkt_points(m.group(1)))
    return None


def load_json(text: str) -> Any:
    """Parse JSON text, returning None when it is not JSON (the one parsing boundary)."""
    try:
        return json.loads(text)
    except ValueError:
        return None


def feature_from_json_text(fid: str, text: str) -> Feature | None:
    """A single GeoJSON geometry, or a Feature wrapping one."""
    data = load_json(text)
    if not isinstance(data, dict):
        return None
    if data.get("type") == "Feature":
        return feature_from_geometry(fid, data.get("geometry"))
    return feature_from_geometry(fid, data)


def parse_geojson_collection(text: str) -> Document | None:
    data = load_json(text)
    if not (isinstance(data, dict) and data.get("type") == "FeatureCollection"):
        return None
    items = data.get("features")
    if not isinstance(items, list):
        return None
    features = []
    for index, item in enumerate(items, start=1):
        geometry = item.get("geometry") if isinstance(item, dict) else None
        feature = feature_from_geometry(f"F{index}", geometry)
        if feature is None:
            return None  # one unrepresentable feature makes the file unsafe to summarise
        features.append(feature)
    return Document(tuple(features))


_GEOJSON_TYPES = {"point": "Point", "line": "LineString", "polygon": "Polygon"}


def to_geojson(doc: Document) -> str:
    """Compact GeoJSON text for a document (used by tests, the demo and the benchmark)."""
    items = []
    for feature in doc.features:
        coords: Any = [list(p) for p in feature.floats()]
        match feature.kind:
            case "point":
                coords = coords[0]
            case "polygon":
                coords = [coords]
        geometry = {"type": _GEOJSON_TYPES[feature.kind], "coordinates": coords}
        items.append({"type": "Feature", "properties": {"id": feature.fid}, "geometry": geometry})
    return json.dumps({"type": "FeatureCollection", "features": items}, separators=(",", ":"))
