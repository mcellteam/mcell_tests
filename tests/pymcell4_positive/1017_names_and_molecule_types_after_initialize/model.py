#!/usr/bin/env python3

# After Model.initialize(), names can't be changed, and neither can molecule
# types that no species uses; adding a molecule type is refused too. Such
# changes used to be accepted: the simulation kept what initialize() had read,
# while the next checkpoint saved the change. A species renamed this way
# made the checkpoint impossible to resume.
#
# The refusals name the object when it has a name and give only its class
# when it has none, also for the setters that a class inherits from a class
# without a name (SurfaceClass from SurfaceProperty, GeometryObject and
# SurfaceRegion from Region) and for ReactionRule's own setter of
# variable_rate.

import sys
import os

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

def refused(what):
    return what + ' cannot be set after model is initialized.'

a = m.Species('a', diffusion_constant_3d = 1e-6)
b = m.Species('b', diffusion_constant_3d = 1e-6)
# a molecule type that no species uses
e = m.ElementaryMoleculeType('E', diffusion_constant_3d = 1e-6)

a_to_b = m.ReactionRule(name = 'a_to_b', reactants = [a.inst()], products = [b.inst()], fwd_rate = 1)
# a reaction rule without a name
b_to_a = m.ReactionRule(reactants = [b.inst()], products = [a.inst()], fwd_rate = 1)

refl = m.SurfaceClass(name = 'refl', type = m.SurfacePropertyType.REFLECTIVE, affected_complex_pattern = a)
top = m.SurfaceRegion(name = 'top', wall_indices = [0, 1], surface_class = refl)
box = m.geometry_utils.create_box('box', 1)
box.surface_regions = [top]

rel = m.ReleaseSite(name = 'rel', complex = a, region = box, number_to_release = 10)
count = m.Count(name = 'c_a', expression = m.CountTerm(species_pattern = a.inst()),
    file_name = 'react_data/a.dat')

model = m.Model()
model.add_species(a)
model.add_species(b)
model.add_elementary_molecule_type(e)
model.add_reaction_rule(a_to_b)
model.add_reaction_rule(b_to_a)
model.add_surface_class(refl)
model.add_geometry_object(box)
model.add_release_site(rel)
model.add_count(count)
model.config.total_iterations = 2

# before initialize(), names and molecule types can be changed
rel.name = 'rel_a'
e.diffusion_constant_3d = 2e-6

model.initialize()

def check_refused(change, message):
    try:
        change()
    except RuntimeError as err:
        assert str(err) == message, str(err)
    else:
        assert False, 'Not refused: ' + message

# names, with the name the object has
for obj, cls in [(a, 'Species'), (a_to_b, 'ReactionRule'), (refl, 'SurfaceClass'),
        (top, 'SurfaceRegion'), (box, 'GeometryObject'), (rel, 'ReleaseSite'),
        (count, 'Count'), (e, 'ElementaryMoleculeType')]:
    old_name = obj.name
    check_refused(lambda: setattr(obj, 'name', 'new_name'),
        refused("Value 'name' of object with name " + old_name + ' (class ' + cls + ')'))
    assert obj.name == old_name

# a molecule type that no species uses
check_refused(lambda: setattr(e, 'diffusion_constant_3d', 3e-6),
    refused("Value 'diffusion_constant_3d' of object with name E (class ElementaryMoleculeType)"))
check_refused(lambda: model.add_elementary_molecule_type(m.ElementaryMoleculeType('F', diffusion_constant_3d = 1e-6)),
    'It is not possible to add ElementaryMoleculeType after a model is initialized.')

# setters inherited from a class without a name still name the object
check_refused(lambda: setattr(refl, 'type', m.SurfacePropertyType.ABSORPTIVE),
    refused("Value 'type' of object with name refl (class SurfaceClass)"))
check_refused(lambda: setattr(box, 'node_type', m.RegionNodeType.LEAF_GEOMETRY_OBJECT),
    refused("Value 'node_type' of object with name box (class GeometryObject)"))
check_refused(lambda: setattr(top, 'node_type', m.RegionNodeType.LEAF_SURFACE_REGION),
    refused("Value 'node_type' of object with name top (class SurfaceRegion)"))

# objects without a name give their class, also in ReactionRule's own
# setter of variable_rate
check_refused(lambda: setattr(b_to_a, 'reactants', [a.inst()]),
    refused("Value 'reactants' of ReactionRule"))
check_refused(lambda: setattr(b_to_a, 'variable_rate', [[0.0, 1.0]]),
    refused("Value 'variable_rate' of ReactionRule"))
check_refused(lambda: setattr(model.config, 'time_step', 2e-6),
    refused("Value 'time_step' of Config"))

model.run_iterations(2)
model.end_simulation()
print('Passed: names and lone molecule types are refused after initialize().')
