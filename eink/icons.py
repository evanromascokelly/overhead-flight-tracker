"""Vector icons drawn with PIL primitives (black = 0, white = 255)."""

import math

BLACK = 0
WHITE = 255

# Top-down aircraft silhouette pointing up, in a unit box (right half; mirrored).
_PLANE_RIGHT = [
    (0.50, 0.00),
    (0.56, 0.06),
    (0.57, 0.34),
    (0.98, 0.56),
    (0.98, 0.65),
    (0.57, 0.53),
    (0.55, 0.80),
    (0.70, 0.91),
    (0.70, 0.98),
    (0.50, 0.93),
]


def plane(draw, box, heading=0, fill=BLACK):
    """Aircraft silhouette inside box (x0, y0, x1, y1), rotated to heading (deg)."""
    x0, y0, x1, y1 = box
    size = min(x1 - x0, y1 - y0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    right = _PLANE_RIGHT
    left = [(1 - x, y) for x, y in reversed(right[1:-1])]
    points = right + left

    angle = math.radians(heading)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    rotated = []
    for x, y in points:
        dx, dy = (x - 0.5) * size, (y - 0.5) * size
        rotated.append((cx + dx * cos_a - dy * sin_a, cy + dx * sin_a + dy * cos_a))
    draw.polygon(rotated, fill=fill)


def _ellipse_points(cx, cy, rx, ry, n=20):
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n))
            for i in range(n)]


def _bar(x0, y0, x1, y1, half_width):
    """Quadrilateral of the given half width along the line (x0, y0)-(x1, y1)."""
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy) or 1
    nx, ny = -dy / length * half_width, dx / length * half_width
    return [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]


# Top-down helicopter pointing up, in a unit box: cabin, tail boom, tail
# rotor and two crossed main-rotor blades.
# Everything stays within 0.5 of the centre, so it fits the box at any heading.
_ROTOR = 0.40  # blade half-length
_HUB = (0.50, 0.40)
_HELICOPTER = [
    _ellipse_points(_HUB[0], _HUB[1] + 0.02, 0.11, 0.17),  # cabin
    [(0.47, 0.54), (0.53, 0.54), (0.515, 0.93), (0.485, 0.93)],  # tail boom
    _bar(0.42, 0.91, 0.58, 0.91, 0.028),  # tail rotor
] + [
    _bar(_HUB[0] - _ROTOR * math.cos(a), _HUB[1] - _ROTOR * math.sin(a),
         _HUB[0] + _ROTOR * math.cos(a), _HUB[1] + _ROTOR * math.sin(a), 0.03)
    for a in (math.radians(45), math.radians(135))  # main-rotor blades
]


def helicopter(draw, box, heading=0, fill=BLACK):
    """Helicopter silhouette inside box (x0, y0, x1, y1), rotated to heading (deg)."""
    x0, y0, x1, y1 = box
    size = min(x1 - x0, y1 - y0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    angle = math.radians(heading)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    for shape in _HELICOPTER:
        rotated = []
        for x, y in shape:
            dx, dy = (x - 0.5) * size, (y - 0.5) * size
            rotated.append((cx + dx * cos_a - dy * sin_a, cy + dx * sin_a + dy * cos_a))
        draw.polygon(rotated, fill=fill)


def aircraft(draw, box, heading=0, rotorcraft=False, fill=BLACK):
    """Plane or helicopter silhouette."""
    (helicopter if rotorcraft else plane)(draw, box, heading, fill)


def triangle_up(draw, cx, cy, size, fill=BLACK):
    h = size * 0.87
    draw.polygon(
        [(cx, cy - h / 2), (cx + size / 2, cy + h / 2), (cx - size / 2, cy + h / 2)],
        fill=fill,
    )


def triangle_down(draw, cx, cy, size, fill=BLACK):
    h = size * 0.87
    draw.polygon(
        [(cx, cy + h / 2), (cx + size / 2, cy - h / 2), (cx - size / 2, cy - h / 2)],
        fill=fill,
    )


def vertical_trend(draw, cx, cy, size, vertical_speed, fill=BLACK):
    """Climbing / descending marker; nothing when roughly level (ft/min)."""
    if vertical_speed is None:
        return
    if vertical_speed > 300:
        triangle_up(draw, cx, cy, size, fill)
    elif vertical_speed < -300:
        triangle_down(draw, cx, cy, size, fill)


def arrow_right(draw, x0, cy, length, thickness=4, head=None, fill=BLACK):
    head = head or thickness * 3
    draw.rectangle(
        (x0, cy - thickness / 2, x0 + length - head + 1, cy + thickness / 2 - 1),
        fill=fill,
    )
    draw.polygon(
        [
            (x0 + length, cy),
            (x0 + length - head, cy - head * 0.6),
            (x0 + length - head, cy + head * 0.6),
        ],
        fill=fill,
    )


# --- Weather ---------------------------------------------------------------


def _sun(draw, cx, cy, r, stroke):
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=BLACK, width=stroke)
    for i in range(8):
        a = math.radians(i * 45)
        r1, r2 = r * 1.4, r * 1.9
        draw.line(
            (cx + r1 * math.cos(a), cy + r1 * math.sin(a),
             cx + r2 * math.cos(a), cy + r2 * math.sin(a)),
            fill=BLACK,
            width=stroke,
        )


def _cloud_shapes(x0, y0, w, h, inset):
    """Circles and a rounded base making up a cloud, shrunk by inset."""
    return [
        ("ellipse", (x0 + 0.08 * w + inset, y0 + 0.42 * h + inset,
                     x0 + 0.46 * w - inset, y0 + 0.95 * h - inset)),
        ("ellipse", (x0 + 0.26 * w + inset, y0 + 0.10 * h + inset,
                     x0 + 0.74 * w - inset, y0 + 0.80 * h - inset)),
        ("ellipse", (x0 + 0.56 * w + inset, y0 + 0.36 * h + inset,
                     x0 + 0.94 * w - inset, y0 + 0.95 * h - inset)),
        ("rect", (x0 + 0.27 * w, y0 + 0.62 * h + inset,
                  x0 + 0.75 * w, y0 + 0.95 * h - inset)),
    ]


def _cloud(draw, x0, y0, w, h, stroke):
    for kind, box in _cloud_shapes(x0, y0, w, h, 0):
        (draw.ellipse if kind == "ellipse" else draw.rectangle)(box, fill=BLACK)
    for kind, box in _cloud_shapes(x0, y0, w, h, stroke):
        (draw.ellipse if kind == "ellipse" else draw.rectangle)(box, fill=WHITE)


def _moon(draw, cx, cy, r):
    """Crescent moon: a disc with a white disc offset over its upper right."""
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=BLACK)
    draw.ellipse(
        (cx - r + r * 0.55, cy - r - r * 0.2, cx + r + r * 0.55, cy + r - r * 0.2),
        fill=WHITE,
    )


WEATHER_CONDITIONS = ("sun", "partly", "cloudy", "rain", "snow", "fog", "thunder",
                      "night", "partly_night")


def weather(draw, box, condition):
    """Weather icon inside box. condition: one of WEATHER_CONDITIONS; "night"
    and "partly_night" are "sun" and "partly" with a moon instead of the sun."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    stroke = max(2, round(min(w, h) / 22))

    if condition == "sun":
        r = min(w, h) * 0.24
        _sun(draw, x0 + w / 2, y0 + h / 2, r, stroke)
        return

    if condition == "night":
        _moon(draw, x0 + w / 2, y0 + h / 2, min(w, h) * 0.38)
        return

    if condition == "fog":
        for i in range(4):
            y = y0 + h * (0.25 + i * 0.17)
            inset = w * (0.08 if i % 2 else 0.18)
            draw.line((x0 + inset, y, x1 - inset, y), fill=BLACK, width=stroke)
        return

    cloud_h = h * 0.62 if condition in ("rain", "snow", "thunder") else h * 0.8
    cloud_y = y0 + (0 if cloud_h < h * 0.7 else h * 0.1)

    if condition in ("partly", "partly_night"):
        r = min(w, h) * 0.17
        if condition == "partly":
            _sun(draw, x0 + w * 0.66, y0 + h * 0.32, r, stroke)
        else:
            _moon(draw, x0 + w * 0.66, y0 + h * 0.30, r * 1.35)
        _cloud(draw, x0, y0 + h * 0.25, w * 0.78, h * 0.72, stroke)
        return

    _cloud(draw, x0, cloud_y, w, cloud_h, stroke)
    below = cloud_y + cloud_h

    if condition == "rain":
        for i in range(4):
            x = x0 + w * (0.26 + i * 0.16)
            draw.line(
                (x, below + h * 0.06, x - w * 0.06, below + h * 0.30),
                fill=BLACK,
                width=stroke,
            )
    elif condition == "snow":
        r = stroke * 1.1
        for i, dy in enumerate((0.10, 0.26, 0.10, 0.26)):
            x = x0 + w * (0.26 + i * 0.16)
            y = below + h * dy
            draw.ellipse((x - r, y - r, x + r, y + r), fill=BLACK)
    elif condition == "thunder":
        cx = x0 + w * 0.5
        top = below - h * 0.08
        draw.polygon(
            [
                (cx + w * 0.04, top),
                (cx - w * 0.10, below + h * 0.18),
                (cx + w * 0.01, below + h * 0.18),
                (cx - w * 0.06, below + h * 0.36),
                (cx + w * 0.12, below + h * 0.10),
                (cx + w * 0.01, below + h * 0.10),
                (cx + w * 0.08, top),
            ],
            fill=BLACK,
        )


def cake(draw, box, fill=BLACK, background=WHITE):
    """Two-tier birthday cake with three lit candles, inside box."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    cx = x0 + w / 2
    stroke = max(2, round(w / 20))

    # Tiers
    bottom = (x0 + w * 0.06, y0 + h * 0.62, x1 - w * 0.06, y1)
    top = (x0 + w * 0.20, y0 + h * 0.40, x1 - w * 0.20, y0 + h * 0.62)
    draw.rounded_rectangle(bottom, radius=stroke * 2, fill=fill)
    draw.rounded_rectangle(top, radius=stroke * 2, fill=fill)

    # Icing drips: background-coloured scallops along each tier's top edge
    for x_start, x_end, y in ((bottom[0], bottom[2], bottom[1]), (top[0], top[2], top[1])):
        n = 5
        step = (x_end - x_start) / n
        for i in range(n):
            ex = x_start + step * i + step / 2
            r = step * 0.28
            draw.ellipse((ex - r, y + stroke, ex + r, y + stroke + r * 2), fill=background)

    # Candles and flames
    for dx in (-0.18, 0, 0.18):
        x = cx + w * dx
        draw.rectangle((x - stroke / 2 - 1, y0 + h * 0.22, x + stroke / 2 + 1, top[1]), fill=fill)
        fr = w * 0.045
        draw.ellipse((x - fr, y0 + h * 0.06, x + fr, y0 + h * 0.18), fill=fill)
