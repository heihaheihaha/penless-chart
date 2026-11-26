"""Convert a binarized writing cell into TrueType outlines without filling counters."""

import numpy as np


def trace_mask(mask):
    """Follow pixel edges, with ink on the right and opposite winding for holes."""
    padded = np.pad(mask, 1)
    inner = padded[1:-1, 1:-1]
    edges = {}
    for neighbor, start, end in (
        (padded[:-2, 1:-1], (0, 0), (1, 0)),
        (padded[1:-1, 2:], (1, 0), (1, 1)),
        (padded[2:, 1:-1], (1, 1), (0, 1)),
        (padded[1:-1, :-2], (0, 1), (0, 0)),
    ):
        ys, xs = np.nonzero(inner & ~neighbor)
        for x, y in zip(xs.tolist(), ys.tolist()):
            origin = (x + start[0], y + start[1])
            edges.setdefault(origin, []).append((x + end[0], y + end[1]))

    contours = []
    while edges:
        origin = point = next(iter(edges))
        previous = None
        vertices = []
        while True:
            choices = edges[point]
            if len(choices) > 1 and previous is not None:
                dx = point[0] - previous[0]
                dy = point[1] - previous[1]
                right = (point[0] - dy, point[1] + dx)
                next_point = right if right in choices else choices[0]
            else:
                next_point = choices[0]
            choices.remove(next_point)
            if not choices:
                del edges[point]
            vertices.append(point)
            previous, point = point, next_point
            if point == origin:
                break

        area = sum(a[0] * b[1] - b[0] * a[1]
                   for a, b in zip(vertices, vertices[1:] + vertices[:1]))
        if abs(area) < 10:  # Ignore isolated scan dust below five pixels.
            continue
        corners = []
        for index, point in enumerate(vertices):
            before = vertices[index - 1]
            after = vertices[(index + 1) % len(vertices)]
            if before[0] != point[0] or point[0] != after[0]:
                if before[1] != point[1] or point[1] != after[1]:
                    corners.append(point)
        contours.append(corners)
    return contours


def to_font_units(contours, guide_y, guide_height, editor):
    ratio = editor.body_height / guide_height
    left = min(x for contour in contours for x, _ in contour)
    right = max(x for contour in contours for x, _ in contour)
    bearing = max(1, round(editor.audit['units_per_em'] * .025))
    return {
        'contours': [[(round((x - left) * ratio) + bearing,
                       round(editor.baseline + (guide_y - y) * ratio))
                      for x, y in contour] for contour in contours],
        'advance': round((right - left) * ratio) + 2 * bearing,
        'scale': 1,
    }
