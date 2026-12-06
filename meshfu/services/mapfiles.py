"""Reading the map file formats that need a library: PMTiles, GeoTIFF, GeoPackage, shapefiles and the like.

Each reader is an existing, widely used tool, and each is optional: a format whose tool is not installed is
refused with the name of what to install, and everything else keeps working.
  pmtiles    PMTiles archives (raster or vector tiles), as a file or read in pieces from a web address
  rio-tiler  GeoTIFF and other georeferenced pictures (through GDAL): cut into map tiles as they are asked for
  fiona      GeoPackage, shapefile (zipped), FlatGeobuf, GML, DXF, TopoJSON, MapInfo (through GDAL): read into GeoJSON
"""
import gzip, json, os, sqlite3, urllib.request

MAX_FEATURES, MAX_SHAPES_BYTES = 200_000, 96 * 1024 ** 2
PICTURE_KINDS = {1: "pbf", 2: "png", 3: "jpg", 4: "webp", 5: "avif"}        # PMTiles tile types


class MapFileError(Exception):
    pass


def _need(module, extra):
    try:
        return __import__(module)
    except ImportError:
        raise MapFileError("This file type needs the %s package on the server (pip install %s)." % (extra, extra))


def unzipped(data):
    """Vector tiles are usually stored gzipped; a browser wants them plain."""
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


# ---- PMTiles
_pieces = {}                                    # (source, offset, length) -> bytes: the directories of archives read over the web


def _reader(path=None, url=None, agent="MeshFu"):
    _need("pmtiles", "pmtiles")
    from pmtiles.reader import Reader
    if path:
        fh = open(path, "rb")

        def get(offset, length):
            fh.seek(offset)
            return fh.read(length)
        return Reader(get), fh

    def get(offset, length):
        key = (url, offset, length)
        if key not in _pieces:
            req = urllib.request.Request(url, headers={"User-Agent": agent, "Range": "bytes=%d-%d" % (offset, offset + length - 1)})
            with urllib.request.urlopen(req, timeout=20) as r:
                if r.status != 206:
                    raise MapFileError("That server does not give out parts of a file, which a PMTiles address needs.")
                data = r.read()
            if length > 65536:
                return data                     # a large tile: not kept here (the tile cache keeps it)
            if len(_pieces) > 400:
                _pieces.clear()
            _pieces[key] = data
        return _pieces[key]
    return Reader(get), None


def pmtiles_about(path=None, url=None, agent="MeshFu"):
    """What a PMTiles archive holds: {format, minzoom, maxzoom, vector_layers, attribution, bounds}."""
    try:
        reader, fh = _reader(path, url, agent)
        try:
            h, meta = reader.header(), reader.metadata() or {}
        finally:
            if fh:
                fh.close()
    except MapFileError:
        raise
    except Exception as e:
        raise MapFileError("That is not a readable PMTiles archive: %s" % (str(e)[:100] or e.__class__.__name__))
    kind = h.get("tile_type")
    fmt = PICTURE_KINDS.get(getattr(kind, "value", kind))
    if not fmt:
        raise MapFileError("That PMTiles archive holds a kind of tile MeshFu does not know.")
    return {"format": fmt, "minzoom": int(h.get("min_zoom") or 0), "maxzoom": int(h.get("max_zoom") or 14), "attribution": str(meta.get("attribution") or "")[:200],
            "vector_layers": [str(v.get("id"))[:60] for v in (meta.get("vector_layers") or []) if v.get("id")][:60],
            "bounds": [h.get("min_lon_e7", 0) / 1e7, h.get("min_lat_e7", 0) / 1e7, h.get("max_lon_e7", 0) / 1e7, h.get("max_lat_e7", 0) / 1e7]}


def pmtiles_tile(z, x, y, path=None, url=None, agent="MeshFu"):
    reader, fh = _reader(path, url, agent)
    try:
        data = reader.get(z, x, y)
    finally:
        if fh:
            fh.close()
    return unzipped(data) if data else None


def mbtiles_vector_layers(meta):
    try:
        return [str(v.get("id"))[:60] for v in json.loads(meta.get("json") or "{}").get("vector_layers") or [] if v.get("id")][:60]
    except (ValueError, AttributeError):
        return []


# ---- georeferenced pictures (GeoTIFF and whatever else GDAL reads as a raster, GeoPackage tiles included)
def raster_about(path):
    _need("rio_tiler", "rio-tiler")
    from rio_tiler.io import Reader
    try:
        with Reader(path) as src:
            if src.dataset.crs is None:
                raise MapFileError("That picture does not say where on the earth it is (it has no georeferencing).")
            info, stretch = src.info(), None
            if src.dataset.dtypes[0] != "uint8":                    # heights, temperatures...: shown as a gray picture stretched over the values present
                stats = src.statistics(max_size=1024)
                stretch = [[s.percentile_2, s.percentile_98 if s.percentile_98 > s.percentile_2 else s.percentile_2 + 1] for s in list(stats.values())[:3]]
            w, s, e, n = src.get_geographic_bounds("epsg:4326") if hasattr(src, "get_geographic_bounds") else src.geographic_bounds
            return {"minzoom": int(src.minzoom), "maxzoom": int(src.maxzoom), "bounds": [w, s, e, n], "bands": len(info.band_metadata), "stretch": stretch}
    except MapFileError:
        raise
    except Exception as e:
        raise MapFileError("That is not a readable georeferenced picture: %s" % (str(e)[:120] or e.__class__.__name__))


def raster_tile(path, z, x, y, about):
    """One 256-pixel PNG tile cut from the picture, or None outside it."""
    from rio_tiler.io import Reader
    from rio_tiler.errors import TileOutsideBounds
    try:
        with Reader(path) as src:
            bands = about.get("bands") or 1
            img = src.tile(x, y, z, tilesize=256, indexes=(1, 2, 3) if bands >= 3 else 1)
            cmap = None
            if about.get("stretch"):
                img.rescale(in_range=[tuple(r) for r in about["stretch"]][:1 if bands < 3 else 3])
            elif bands < 3:
                try:
                    cmap = src.dataset.colormap(1)                  # a picture drawn with a fixed set of colors (a scanned map, land cover)
                except ValueError:
                    cmap = None
            return img.render(img_format="PNG", colormap=cmap) if cmap else img.render(img_format="PNG")
    except TileOutsideBounds:
        return None


# ---- GeoPackage and other files of shapes
def gpkg_holds(path):
    """What a GeoPackage holds: 'features', 'tiles' or None."""
    try:
        db = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
        try:
            kinds = {r[0] for r in db.execute("SELECT data_type FROM gpkg_contents")}
        finally:
            db.close()
    except sqlite3.Error:
        raise MapFileError("That is not a readable GeoPackage.")
    return "features" if "features" in kinds else "tiles" if "tiles" in kinds else None


def shapes_from(path):
    """Every layer of a vector file as one GeoJSON collection in latitude and longitude."""
    fiona = _need("fiona", "fiona")
    from fiona.transform import transform_geom
    feats, size = [], 0
    try:
        for layer in fiona.listlayers(path):
            with fiona.open(path, layer=layer) as src:
                crs = src.crs
                turn = bool(crs) and crs.to_epsg() != 4326
                for f in src:
                    g = f.geometry
                    if g is None:
                        continue
                    g = transform_geom(crs, "EPSG:4326", g, antimeridian_cutting=True) if turn else g
                    g = json.loads(json.dumps(g.__geo_interface__ if hasattr(g, "__geo_interface__") else dict(g)))
                    props = {k: v for k, v in dict(f.properties).items() if isinstance(v, (str, int, float, bool)) and len(str(v)) <= 300}
                    lower = {k.lower(): v for k, v in props.items()}
                    name = lower.get("name") or lower.get("title") or lower.get("label")
                    if name is not None and "name" not in props:
                        props["name"] = str(name)
                    props["layer"] = layer
                    feats.append({"type": "Feature", "properties": props, "geometry": g})
                    size += len(json.dumps(g))
                    if len(feats) > MAX_FEATURES or size > MAX_SHAPES_BYTES:
                        raise MapFileError("That file holds more shapes than a browser can draw at once (over %d, or over %d MB). Cut it to the area you need, or turn it into vector tiles (PMTiles or MBTiles)."
                                           % (MAX_FEATURES, MAX_SHAPES_BYTES // 1024 ** 2))
    except MapFileError:
        raise
    except Exception as e:
        raise MapFileError("That file could not be read: %s" % (str(e)[:120] or e.__class__.__name__))
    if not feats:
        raise MapFileError("No shapes were found in that file.")
    return {"type": "FeatureCollection", "features": feats}
