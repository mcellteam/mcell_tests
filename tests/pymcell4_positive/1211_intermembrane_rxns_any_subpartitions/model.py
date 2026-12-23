#!/usr/bin/env python3

# Reactions between surface molecules of two membranes must not depend on the subpartitions, which
# only speed up the search for partners. MCell looked for partners only in the subpartition of the
# molecule itself. When the border of two subpartitions was in the gap between the membranes, no
# reaction happened.
#
# Two boxes of 0.2 um with sides of small triangles, 10 nm apart, the middle of the gap at
# (0.25, 0.25, 0.25) um. 500 S in the membrane PM1 of one box, 500 T in the membrane PM2 of the other,
# S@PM1 + T@PM2 -> U@PM1 + V@PM2, interaction radius 30 nm, 10 iterations of 1 us, seed 1.
#
# The same model runs with subpartitions of several sizes, and with the gap along x, y and z. The
# number of reactions in each iteration must be the same as with the gap well inside one subpartition.
# For that size, the tester also compares the count files with ref_react_data_4.

import sys
import os

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

ITERATIONS = 10
EDGE = 0.2
SQUARES = 10  # along each edge of a box, two triangles each
GAP = 0.01
CENTER = 0.25
RADIUS = 0.03
REACT_DATA = './react_data/seed_00001/'

# um; the borders of the subpartitions are at the multiples of these sizes
REFERENCE_SIZE = 0.5
SIZES = [
    0.25,  # borders in the gap and through the middle of the membranes, along all three axes
    0.1,   # the gap inside a subpartition, borders through the membranes
    0.05,  # as 0.25, and the radius reaches the subpartitions on both sides of the molecule's own
    0.02,  # the radius is larger than a subpartition
]


# a closed box whose sides are SQUARES x SQUARES squares of two triangles
def create_box(name):
    vertices = []
    walls = []
    indices = {}

    def vertex(point):
        if point not in indices:
            indices[point] = len(vertices)
            vertices.append([EDGE * (coord / SQUARES - 0.5) for coord in point])
        return indices[point]

    for axis in range(3):
        for side in (0, SQUARES):
            for i in range(SQUARES):
                for j in range(SQUARES):
                    corners = []
                    for u, v in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)):
                        point = [0, 0, 0]
                        point[axis], point[(axis + 1) % 3], point[(axis + 2) % 3] = side, u, v
                        corners.append(vertex(tuple(point)))
                    if side == 0:
                        corners.reverse()  # all triangles face outwards
                    walls.append([corners[0], corners[1], corners[2]])
                    walls.append([corners[0], corners[2], corners[3]])
    return m.GeometryObject(name, vertices, walls)


# returns the number of reactions after each iteration
def run(axis, subpartition_size, volume_rxn = False):
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = ITERATIONS
    model.config.partition_dimension = 1
    model.config.subpartition_dimension = subpartition_size
    model.config.intermembrane_interaction_radius = RADIUS

    for name, membrane, side in [('CP1', 'PM1', -1), ('CP2', 'PM2', 1)]:
        box = create_box(name)
        position = [CENTER, CENTER, CENTER]
        position[axis] += side * (EDGE + GAP) / 2
        box.translate(position)
        box.is_bngl_compartment = True
        box.surface_compartment_name = membrane
        model.add_geometry_object(box)

    model.load_bngl('model.bngl')
    if volume_rxn:
        model.load_bngl('volume_rxn.bngl')
    rxn = model.find_reaction_rule('s_plus_t')
    rxn.is_intermembrane_surface_reaction = True
    name = 'rxns_%s_%dnm' % ('xyz'[axis], round(1000 * subpartition_size)) + ('_volume_rxn' if volume_rxn else '')
    count = m.Count(
        name = name, expression = m.CountTerm(reaction_rule = rxn), file_name = REACT_DATA + name + '.dat')
    model.add_count(count)

    model.initialize()
    res = []
    for _ in range(ITERATIONS):
        model.run_iterations(1)
        res.append(int(count.get_current_value()))
    model.end_simulation()
    return res


for axis in range(3):
    expected = run(axis, REFERENCE_SIZE)
    assert expected[-1] >= 40, 'only ' + str(expected[-1]) + ' reactions'
    for size in SIZES:
        # with a reaction of volume molecules in the model, the walls close to a border belong to the
        # subpartitions on both sides of it, which hid the missing reactions
        for volume_rxn in (False, True) if axis == 0 else (False,):
            rxns = run(axis, size, volume_rxn)
            assert rxns == expected, 'gap along %s, subpartitions of %g um%s: %s reactions instead of %s' % (
                'xyz'[axis], size, ', with a reaction of volume molecules' if volume_rxn else '', rxns, expected)
