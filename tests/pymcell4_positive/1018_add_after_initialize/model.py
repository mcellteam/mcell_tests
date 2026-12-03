#!/usr/bin/env python3

# After Model.initialize(), each of the eleven add_* calls of Model is refused
# with "It is not possible to add <class> after a model is initialized.", and
# nothing is added. Model.add_count names Observables. The model still runs
# after the refusals.

import sys
import os

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

a = m.Species('a', diffusion_constant_3d = 1e-6)
box = m.geometry_utils.create_box('box', 1)
rel = m.ReleaseSite(name = 'rel', complex = a, region = box, number_to_release = 10)
count = m.Count(name = 'c_a', expression = m.CountTerm(species_pattern = a.inst()),
    file_name = 'react_data/a.dat')

model = m.Model()
model.add_species(a)
model.add_geometry_object(box)
model.add_release_site(rel)
model.add_count(count)
model.config.total_iterations = 2

model.initialize()

def sizes():
    return [len(model.species), len(model.reaction_rules), len(model.surface_classes),
        len(model.elementary_molecule_types), len(model.release_sites),
        len(model.geometry_objects), len(model.viz_outputs), len(model.counts)]

def check_refused(add, what):
    message = 'It is not possible to add ' + what + ' after a model is initialized.'
    before = sizes()
    try:
        add()
    except RuntimeError as err:
        assert str(err) == message, str(err)
    else:
        assert False, 'Not refused: ' + message
    assert sizes() == before, 'Added although refused: ' + message

b = m.Species('b', diffusion_constant_3d = 1e-6)

check_refused(lambda: model.add_subsystem(m.Subsystem()), 'Subsystem')
check_refused(lambda: model.add_instantiation(m.Instantiation()), 'Instantiation')
check_refused(lambda: model.add_observables(m.Observables()), 'Observables')
check_refused(lambda: model.add_species(b), 'Species')
check_refused(lambda: model.add_reaction_rule(
        m.ReactionRule(name = 'a_to_b', reactants = [a.inst()], products = [b.inst()], fwd_rate = 1)),
    'ReactionRule')
check_refused(lambda: model.add_surface_class(
        m.SurfaceClass(name = 'refl', type = m.SurfacePropertyType.REFLECTIVE, affected_complex_pattern = a)),
    'SurfaceClass')
check_refused(lambda: model.add_elementary_molecule_type(
        m.ElementaryMoleculeType('E', diffusion_constant_3d = 1e-6)),
    'ElementaryMoleculeType')
check_refused(lambda: model.add_release_site(
        m.ReleaseSite(name = 'rel_2', complex = a, region = box, number_to_release = 1)),
    'ReleaseSite')
check_refused(lambda: model.add_geometry_object(m.geometry_utils.create_box('box_2', 0.5)),
    'GeometryObject')
check_refused(lambda: model.add_viz_output(
        m.VizOutput(output_files_prefix = './viz_data/seed_00001/Scene')),
    'VizOutput')
check_refused(lambda: model.add_count(
        m.Count(name = 'c_a_2', expression = m.CountTerm(species_pattern = a.inst()),
            file_name = 'react_data/a_2.dat')),
    'Observables')

model.run_iterations(2)
model.end_simulation()
print('Passed: every add_* call of Model is refused after initialize().')
