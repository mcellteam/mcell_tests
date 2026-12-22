#!/usr/bin/env python3

# A volume molecule that a reaction on a surface keeps goes on diffusing in the same iteration, from
# the point where it hit the surface. When the reaction's product made the array of molecules grow,
# MCell went on with the molecule's old copy instead: the run crashed, or the molecule went on from
# where it was before the hit, depending on the model and the seed.
#
# Two models of a closed 0.5 um box, 50 iterations of 1 us, seed 1:
# - 'enzyme' (enzyme.bngl): 500 volume molecules E and 500 surface molecules R,
#   E@IN + R(y~0) -> E@IN + R(y~P), an enzyme that changes a protein in the membrane;
# - 'surface_class': 500 volume molecules A that react with the reactive surface class of the box and
#   leave a volume molecule C behind, A -> A + C. BNGL has no surface classes, so this rule is made
#   with the Python API.
# All products come from the reactions that keep E or A, so the array grows in one of these.
#
# In each row of the count files, no E or A is lost, and there is one R(y~P) or C per reaction. The
# tester compares the count files and the last frames with ref_react_data_4 and ref_viz_data_4: with
# the old copy, both models gave other results from that reaction on.

import sys
import os

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

ITERATIONS = 50
RELEASED = 500  # of each reactant
EDGE = 0.5
REACT_DATA = './react_data/seed_00001/'
VIZ_DATA = './viz_data/seed_00001/'


def new_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = ITERATIONS
    return model


def add_last_frame(model, name):
    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = VIZ_DATA + name, every_n_timesteps = ITERATIONS))


def add_rxn_count(model, name, rxn):
    model.add_count(m.Count(
        name = name, expression = m.CountTerm(reaction_rule = rxn), file_name = REACT_DATA + name + '.dat'))


def enzyme():
    model = new_model()
    box = m.geometry_utils.create_box('CP', EDGE)
    box.is_bngl_compartment = True
    box.surface_compartment_name = 'PM'
    model.add_geometry_object(box)
    model.load_bngl('enzyme.bngl', REACT_DATA)
    add_rxn_count(model, 'enzyme_rxns', model.find_reaction_rule('phosphorylation'))
    add_last_frame(model, 'enzyme')
    return model


def surface_class():
    model = new_model()
    box = m.geometry_utils.create_box('box', EDGE)
    box.surface_class = m.SurfaceClass(name = 'sc', type = m.SurfacePropertyType.REACTIVE)
    model.add_surface_class(box.surface_class)
    model.add_geometry_object(box)
    a = m.Species(name = 'A', diffusion_constant_3d = 1e-6)
    c = m.Species(name = 'C', diffusion_constant_3d = 1e-6)
    model.add_species(a)
    model.add_species(c)
    # the box's walls face outwards, A and C are behind them
    down = m.Orientation.DOWN
    rxn = m.ReactionRule(
        name = 'a_makes_c',
        reactants = [a.inst(orientation = down), m.Complex('sc', orientation = m.Orientation.UP)],
        products = [a.inst(orientation = down), c.inst(orientation = down)],
        fwd_rate = 1e7)
    model.add_reaction_rule(rxn)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_a', complex = a.inst(), region = box, number_to_release = RELEASED))
    for sp in [a, c]:
        name = 'surface_class_' + sp.name
        model.add_count(m.Count(
            name = name, expression = m.CountTerm(species_pattern = sp.inst()), file_name = REACT_DATA + name + '.dat'))
    add_rxn_count(model, 'surface_class_rxns', rxn)
    add_last_frame(model, 'surface_class')
    return model


def values(name):
    with open(REACT_DATA + name + '.dat') as f:
        res = [float(line.split()[1]) for line in f]
    assert len(res) == ITERATIONS + 1, name + ' has ' + str(len(res)) + ' rows'
    return res


def run(model):
    model.initialize()
    model.run_iterations(ITERATIONS)
    model.end_simulation()


run(enzyme())
rxns = values('enzyme_rxns')
assert values('enzyme_E') == [RELEASED] * (ITERATIONS + 1)
assert values('enzyme_R_P') == rxns
assert values('enzyme_R_0') == [RELEASED - n for n in rxns]

run(surface_class())
rxns = values('surface_class_rxns')
assert values('surface_class_A') == [RELEASED] * (ITERATIONS + 1)
assert values('surface_class_C') == rxns
