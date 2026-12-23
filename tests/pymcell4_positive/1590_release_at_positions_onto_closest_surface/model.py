#!/usr/bin/env python3

# Surface molecules released at given positions (Shape.LIST) go to the closest surface within
# site_diameter, whatever the size of the subpartitions.
#
# MCell looked into at most one neighboring subpartition along each axis. With a site_diameter larger
# than half a subpartition, a molecule could get onto a surface that was not the closest one, or was
# not released. A position far outside of the partition crashed the run.
#
# Two boxes, and positions around them, inside them and outside of the partition. The closest point on
# the boxes is computed here for each position, and the molecule must be there. The molecules do not
# diffuse. The same model runs with subpartitions of several sizes.

import sys
import os

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

# center and edge length, um
BOXES = {'box1': ((-0.31, 0.02, 0.01), 0.3), 'box2': ((0.23, -0.03, 0.04), 0.2)}
PARTITION_SIZE = 2  # from -1 to 1 um along each axis
SITE_DIAMETER = 5  # the largest distance from a position to its surface
SUBPARTITION_SIZES = [0.5, 0.25, 0.1, 0.05]
TILE_DISTANCE = 0.03  # molecules at least this far from each other don't need the same tile

OUTSIDE = [(1.3, 0.01, 0.07), (-0.27, -1.6, 0.03), (0.21, 0.03, 4), (-3, 0.06, -0.05), (2, 2, 2)]


def distance(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


# returns the point on the surface of a box that is the closest one to the position
def closest_point(position, center, edge):
    low = [c - edge / 2 for c in center]
    high = [c + edge / 2 for c in center]
    if all(l < x < h for l, x, h in zip(low, position, high)):
        # inside, the closest one of the six sides
        points = []
        for axis in range(3):
            for side in (low, high):
                point = list(position)
                point[axis] = side[axis]
                points.append(point)
        return min(points, key = lambda point: distance(point, position))
    return [min(max(x, l), h) for l, x, h in zip(low, position, high)]


# positions, and where their molecules must be
positions = []
expected = []
coords = [-0.93 + 0.09 * i for i in range(21)]
for position in OUTSIDE + [(x, y, z) for x in coords for y in coords for z in coords]:
    points = [closest_point(position, center, edge) for center, edge in BOXES.values()]
    points.sort(key = lambda point: distance(point, position))
    if distance(points[1], position) - distance(points[0], position) < 1e-3:
        continue  # both boxes are equally close
    if all(distance(points[0], point) >= TILE_DISTANCE for point in expected):
        positions.append(position)
        expected.append(points[0])
assert positions[:len(OUTSIDE)] == OUTSIDE and len(positions) >= 100, len(positions)

for size in SUBPARTITION_SIZES:
    model = m.Model()
    model.config.total_iterations = 1
    model.config.partition_dimension = PARTITION_SIZE
    model.config.subpartition_dimension = size
    for name, (center, edge) in BOXES.items():
        box = m.geometry_utils.create_box(name, edge)
        box.translate(center)
        model.add_geometry_object(box)
    model.add_species(m.Species('S', diffusion_constant_2d = 0))
    model.add_release_site(m.ReleaseSite(
        name = 'rel', shape = m.Shape.LIST, site_diameter = SITE_DIAMETER,
        molecule_list = [
            m.MoleculeReleaseInfo(m.Complex('S', orientation = m.Orientation.UP), position)
            for position in positions]))
    model.initialize()
    model.run_iterations(1)

    # the molecules are released, and numbered, in the order of the list
    released = [model.get_molecule(id).pos3d for id in sorted(model.get_molecule_ids())]
    assert len(released) == len(positions)
    for position, point, pos3d in zip(positions, expected, released):
        assert distance(pos3d, point) < 1e-6, \
            'subpartitions of %g um, position %s: released at %s, the closest point is %s' % (size, position, pos3d, point)
    model.end_simulation()
