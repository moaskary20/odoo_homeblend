import re

SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[xX×*]\s*(\d+(?:\.\d+)?)")

# مساحة الكرتونة م² من بيان مقاسات الجوهرة. المفتاح (العرض الأصغر، الطول الأكبر).
CARTON_M2_BY_SIZE = {
    (30.0, 44.0): 1.45,
    (30.0, 60.0): 1.44,
    (30.0, 90.0): 1.35,
    (20.0, 60.0): 1.44,
    (25.0, 75.0): 1.125,
    (30.0, 120.0): 1.08,
    (50.0, 150.0): 1.5,
    (60.0, 180.0): 2.16,
    (42.0, 42.0): 1.42,
    (50.0, 50.0): 1.75,
    (60.0, 60.0): 1.44,
    (59.3, 59.3): 1.41,
    (59.6, 59.6): 1.42,
    (80.0, 80.0): 1.28,
    (120.0, 120.0): 2.88,
    (50.0, 100.0): 1.5,
    (60.0, 120.0): 1.44,
    (80.0, 160.0): 2.56,
    (14.0, 85.6): 0.96,
    (14.0, 115.0): 0.97,
    (15.0, 143.0): 1.29,
    (19.5, 160.0): 1.248,
    (14.5, 120.0): 1.04,
    (18.0, 172.0): 1.238,
}

# مقاسات قريبة من الجدول
CARTON_M2_ALIASES = {
    (59.5, 59.5): 1.41,
    (24.5, 74.5): 1.125,
    (60.5, 121.0): 1.44,
}


def parse_tile_size(name):
    match = SIZE_RE.search(name or "")
    if not match:
        return False, False, ""
    width = float(match.group(1))
    height = float(match.group(2))
    label = "%g×%g" % (width, height)
    return width, height, label


def size_key(width, height):
    a, b = (width, height) if width <= height else (height, width)
    return (round(a, 2), round(b, 2))


def tile_area_m2(width, height):
    return round((width / 100.0) * (height / 100.0), 6)


def carton_m2_for_size(width, height, name=""):
    key = size_key(width, height)
    if "R" in (name or "").upper() and key == (60.0, 60.0):
        return 1.8
    if key in CARTON_M2_BY_SIZE:
        return CARTON_M2_BY_SIZE[key]
    if key in CARTON_M2_ALIASES:
        return CARTON_M2_ALIASES[key]
    area = tile_area_m2(width, height)
    if area <= 0:
        return 0.0
    if area >= 1.2:
        return round(area, 3)
    pieces = max(1, round(1.44 / area))
    return round(pieces * area, 3)
