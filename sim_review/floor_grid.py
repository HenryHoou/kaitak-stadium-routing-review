"""Validate raster candidates in the source polygon, including interior holes."""
import numpy as np
import shapely


def covered_centers(polygon, mask, x0, y0, resolution, units):
    # Match the float32 metre coordinates that are actually written to the graph.
    x = (x0 + (np.arange(mask.shape[1]) + .5) * resolution).astype("f4").astype("f8")
    y = (y0 + (np.arange(mask.shape[0]) + .5) * resolution).astype("f4").astype("f8")
    shapely.prepare(polygon)
    return mask & shapely.intersects_xy(polygon, x[None, :] * units, y[:, None] * units)


def covered_steps(polygon, x, y, a, b, units):
    """A diagonal between supported centers can still cut across a hole."""
    keep = np.empty(len(a), dtype=bool)
    shapely.prepare(polygon)
    for start in range(0, len(a), 32768):
        batch = slice(start, start + 32768)
        pair = np.column_stack((a[batch], b[batch]))
        segments = np.stack((x[pair], y[pair]), axis=-1).astype("f8") * units
        keep[batch] = shapely.covers(polygon, shapely.linestrings(segments))
    return keep
