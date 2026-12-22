#!/usr/bin/env python3

# Reactions between surface molecules of two membranes, where a molecule has several partners within
# the interaction radius. MCell tries them one after the other. It went on with the next partner
# after a reaction had used the molecule up, so a molecule that no longer existed reacted again, and
# the run crashed.
#
# Two boxes of 0.2 um, 10 nm apart, with 500 S in the membrane PM1 of one and 500 T in the membrane
# PM2 of the other, S@PM1 + T@PM2 -> U@PM1 + V@PM2, interaction radius 20 nm, 20 iterations of 1 us,
# seed 1.
#
# In each row of the count files, S + U and T + V are 500, and there is one U and one V per reaction.
# The tester also compares the count files with ref_react_data_4.

import sys
import os

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

ITERATIONS = 20
RELEASED = 500  # S and T, each
EDGE = 0.2
GAP = 0.01
# the middle of the gap, away from the borders of the subpartitions, which are at 0 and 0.5 um
GAP_X = 0.25
REACT_DATA = './react_data/seed_00001/'

model = m.Model()
model.config.time_step = 1e-6
model.config.seed = 1
model.config.total_iterations = ITERATIONS
model.config.intermembrane_interaction_radius = 0.02

for name, membrane, side in [('CP1', 'PM1', -1), ('CP2', 'PM2', 1)]:
    box = m.geometry_utils.create_box(name, EDGE)
    box.translate((GAP_X + side * (EDGE + GAP) / 2, 0, 0))
    box.is_bngl_compartment = True
    box.surface_compartment_name = membrane
    model.add_geometry_object(box)

model.load_bngl('model.bngl', REACT_DATA)
rxn = model.find_reaction_rule('s_plus_t')
rxn.is_intermembrane_surface_reaction = True
model.add_count(m.Count(
    name = 'rxns', expression = m.CountTerm(reaction_rule = rxn), file_name = REACT_DATA + 'rxns.dat'))

model.initialize()
model.run_iterations(ITERATIONS)
model.end_simulation()


def values(name):
    with open(REACT_DATA + name + '.dat') as f:
        res = [float(line.split()[1]) for line in f]
    assert len(res) == ITERATIONS + 1, name + ' has ' + str(len(res)) + ' rows'
    return res


rxns = values('rxns')
assert values('U') == rxns
assert values('V') == rxns
assert values('S') == [RELEASED - n for n in rxns]
assert values('T') == [RELEASED - n for n in rxns]
