#!/usr/bin/env python3

# A surface molecule that is still there after its reaction with the surface class of its surface
# gets a new lifetime, as after any other unimolecular reaction. It used to keep the time of the
# reaction, so the reaction was due again at once, and the run never ended.
#
# BNGL has no surface classes, so the two models are made with the Python API; 20 iterations of 1 us,
# seed 1, and a rate of 1e4 /s, which is 0.2 reactions per molecule:
# - 'kept': 500 S on a 0.5 um box, S -> S + C, with C in the volume;
# - 'no_space': S on all 768 tiles of a 0.1 um box, S -> T + U. One product takes the tile of S, and
#   there is no free tile for the other, so the reaction can't happen, and S stays.
#
# In each row of the count files, no S is lost. 'kept' has 109 C at the end; 100 are expected, and
# the mean of other seeds is 100. The tester also compares the count files with ref_react_data_4.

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
REACT_DATA = './react_data/seed_00001/'
UP, DOWN = m.Orientation.UP, m.Orientation.DOWN


def run(name, edge, num_s, species, products):
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = ITERATIONS

    box = m.geometry_utils.create_box('box', edge)
    box.surface_class = m.SurfaceClass(name = 'sc', type = m.SurfacePropertyType.REACTIVE)
    model.add_surface_class(box.surface_class)
    model.add_geometry_object(box)

    for sp in species:
        model.add_species(sp)
        model.add_count(m.Count(
            name = sp.name, expression = m.CountTerm(species_pattern = sp.inst()),
            file_name = REACT_DATA + name + '_' + sp.name + '.dat'))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn', reactants = [m.Complex('S', orientation = UP), m.Complex('sc', orientation = UP)],
        products = products, fwd_rate = 1e4))
    model.add_release_site(m.ReleaseSite(
        name = 'rel_s', complex = m.Complex('S', orientation = UP), region = box, number_to_release = num_s))

    model.initialize()
    model.run_iterations(ITERATIONS)
    model.end_simulation()


def values(name):
    with open(REACT_DATA + name + '.dat') as f:
        res = [float(line.split()[1]) for line in f]
    assert len(res) == ITERATIONS + 1, name + ' has ' + str(len(res)) + ' rows'
    return res


run('kept', 0.5, 500,
    [m.Species(name = 'S', diffusion_constant_2d = 1e-7), m.Species(name = 'C', diffusion_constant_3d = 1e-6)],
    [m.Complex('S', orientation = UP), m.Complex('C', orientation = DOWN)])
assert values('kept_S') == [500] * (ITERATIONS + 1)

run('no_space', 0.1, 768,
    [m.Species(name = name, diffusion_constant_2d = 0) for name in ['S', 'T', 'U']],
    [m.Complex('T', orientation = UP), m.Complex('U', orientation = UP)])
assert values('no_space_S') == [768] * (ITERATIONS + 1)
