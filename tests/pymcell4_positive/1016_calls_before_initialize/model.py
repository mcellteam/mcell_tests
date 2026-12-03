#!/usr/bin/env python3

# The methods of Model that use the simulation raise an error when called
# before Model.initialize(). These used to dereference the simulation object,
# which is null until initialize(), and ended in a segmentation fault.

import sys
import os

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

def must_be_initialized(method_name):
    return 'Model must be initialized before calling ' + method_name + '.'

# each call, with the message it must raise before initialize()
CALLS = [
    (lambda model: model.get_molecule_ids(), must_be_initialized('get_molecule_ids')),
    (lambda model: model.get_molecule(0), must_be_initialized('get_molecule')),
    (lambda model: model.get_species_name(0), must_be_initialized('get_species_name')),
    (lambda model: model.apply_vertex_moves(), must_be_initialized('apply_vertex_moves')),
    (lambda model: model.pair_molecules(0, 1), must_be_initialized('pair_molecules')),
    (lambda model: model.unpair_molecules(0, 1), must_be_initialized('unpair_molecules')),
    (lambda model: model.get_paired_molecule(0), must_be_initialized('get_paired_molecule')),
    (lambda model: model.get_paired_molecules(), must_be_initialized('get_paired_molecules')),
    (lambda model: model.dump_internal_state(), must_be_initialized('dump_internal_state')),
    (lambda model: model.end_simulation(), must_be_initialized('end_simulation')),
    (lambda model: model.schedule_checkpoint(5),
        'Method schedule_checkpoint cannot be called before model initialization.'),
]

a = m.Species('a', diffusion_constant_3d = 1e-6)
box = m.geometry_utils.create_box('box', 1)

model = m.Model()
model.add_species(a)
model.add_geometry_object(box)
model.add_release_site(m.ReleaseSite('rel_a', a, region = box, number_to_release = 10))
model.config.total_iterations = 2

for call, message in CALLS:
    try:
        call(model)
    except RuntimeError as e:
        assert str(e) == message, str(e)
    else:
        assert False, 'Not refused before initialize(): ' + message

# the model is still usable
model.initialize()
model.run_iterations(2)
assert len(model.get_molecule_ids()) == 10
model.end_simulation()
print('Passed: the methods that need an initialized model refuse to run before initialize().')
