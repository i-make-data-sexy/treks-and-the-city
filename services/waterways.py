# ========================================================================
#   About This File
# ========================================================================

"""
Distance from a coordinate to the nearest of a handful of hand-plotted
waterways, for the "near water" tag.

There is no free, ready-made body-of-water dataset already wired into
this app, and pulling in a full GIS stack (shapely, a shoreline
shapefile) is a much heavier dependency than anything else here carries.
The precedent is point_in_polygon() in suggest.py, which handles the
Manhattan and Staten Island geography tags. It shows that a short
hand-plotted list of points is enough, and this module follows the same
shape.

The waypoints below are NOT survey-precision. They are enough points
along each river, bay, and sound to answer "is this coordinate within a
few hundred meters of the water," not to draw an accurate map. They only
cover the NYC metro area and the immediate New Jersey waterfront.
The mark_near_water.py script gates evaluation to places actually within
reach of these lines, and this module makes no claim about anywhere else.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import math



# ========================================================================
#   Global Variables
# ========================================================================

_REF_LAT               = 40.758

_METERS_PER_DEGREE_LAT = 110_540
_METERS_PER_DEGREE_LNG = 111_320 * math.cos(math.radians(_REF_LAT))

WATERWAYS              = {
    "Hudson River": [
        (-73.913, 41.087), (-73.907, 40.933), (-73.953, 40.850),
        (-73.982, 40.792), (-74.008, 40.746), (-74.017, 40.703),
    ],
    "East River": [
        (-73.792, 40.815), (-73.951, 40.762), (-73.966, 40.750),
        (-73.997, 40.706), (-74.014, 40.700),
    ],
    "Harlem River": [
        (-73.928, 40.877), (-73.930, 40.830), (-73.921, 40.800),
    ],
    "Upper New York Bay": [
        (-74.017, 40.703), (-74.016, 40.689), (-74.045, 40.688),
        (-74.044, 40.606),
    ],
    "Newark Bay": [
        (-74.062, 40.822), (-74.130, 40.733), (-74.086, 40.664),
    ],
    "Long Island Sound": [
        (-73.792, 40.815), (-73.786, 40.847), (-73.782, 40.911),
    ],
}



# ========================================================================
#   Distance to Water
# ========================================================================

def _to_xy(lng: float, lat: float) -> tuple:
    """
    Projects a coordinate to flat meters, good enough over a few dozen kilometers

    Args:
        lng (float): Longitude
        lat (float): Latitude

    Returns:
        tuple: The x and y position in meters
    """

    return (lng * _METERS_PER_DEGREE_LNG, lat * _METERS_PER_DEGREE_LAT)


def _point_to_segment_meters(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
) -> float:
    """
    Returns the shortest distance in meters from a point to a line segment, in the flat xy space _to_xy already scaled to

    Args:
        px (float): Point x
        py (float): Point y
        ax (float): Segment start x
        ay (float): Segment start y
        bx (float): Segment end x
        by (float): Segment end y

    Returns:
        float: Distance in meters
    """

    dx, dy = bx - ax, by - ay

    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)

    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    nx, ny = ax + t * dx, ay + t * dy

    return math.hypot(px - nx, py - ny)


def distance_to_water_meters(lat: float, lng: float) -> float | None:
    """
    Returns the shortest distance from a coordinate to the nearest plotted waterway

    Args:
        lat (float): Latitude
        lng (float): Longitude

    Returns:
        float | None: Meters to the nearest plotted waterway, or None when the coordinate is missing
    """

    if lat is None or lng is None:
        return None

    px, py = _to_xy(lng, lat)
    best = None

    for points in WATERWAYS.values():
        xy = [_to_xy(*p) for p in points]

        for (ax, ay), (bx, by) in zip(xy, xy[1:]):
            d = _point_to_segment_meters(px, py, ax, ay, bx, by)
            if best is None or d < best:
                best = d

    return best