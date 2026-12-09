#!/usr/bin/env python3

# What a resumed model keeps from Model.load_checkpoint() until Model.initialize(), and the
# refusals of changes to it, with the errors that name them (decisions 1A, 2A, 3A, 5A, 6A and 9A
# of 2026-12-08, and 3A and 4A of their third round):
# - the setters of the time step, the surface grid density, the geometry, the surface classes and
#   the species names refuse a change when they are called;
# - initialize() refuses edits in place, which call no setter, through checksums that
#   load_checkpoint() records, also of initial surface releases appended to a list;
# - initialize() refuses a checkpoint's reaction rule removed, replaced or moved, one that a script
#   made reversible or irreversible before load_checkpoint(), and a new count that writes a file of
#   the checkpoint's counts; the restore refuses a volume molecule outside a smaller partition.
# The changes that stay allowed are accepted, and after initialize() the setters refuse with the
# messages of a model that did not load a checkpoint.
#
# Volume and surface molecules, closed 1 um box with the region 'top' (walls 0 and 1), whose
# surface class 'sc' absorbs a, and which releases 20 surface molecules sa at the start, red;
# a -> b, c <-> d, and the molecule type A with the component x~0~1, of the species A(x~0); one
# volume molecule o, parked outside the box. 20 iterations of 1 us; 'stopped' stops at its
# checkpoint of iteration 10. Each case runs in a child process in a copy of 'stopped'.

import sys
import os
import shutil
import subprocess

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TOTAL = 20
SAVED = 10
CHECKPOINT = os.path.join('checkpoints', 'seed_00001', 'it_' + str(SAVED))
UP = m.Orientation.UP


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = TOTAL

    sp = {}
    for n in ['a', 'b', 'c', 'd']:
        sp[n] = m.Species(name = n, diffusion_constant_3d = 1e-6)
    sp['o'] = m.Species(name = 'o', diffusion_constant_3d = 0)
    sp['sa'] = m.Species(name = 'sa', diffusion_constant_2d = 1e-7)
    x = m.ComponentType('x', states = ['0', '1'])
    A = m.ElementaryMoleculeType('A', components = [x], diffusion_constant_3d = 1e-6)
    sp['A'] = m.Species('A(x~0)')
    for s in sp.values():
        model.add_species(s)
    model.add_elementary_molecule_type(A)

    sc = m.SurfaceClass('sc', type = m.SurfacePropertyType.ABSORPTIVE, affected_complex_pattern = sp['a'].inst())
    model.add_surface_class(sc)
    box = m.geometry_utils.create_box('box', 1.0)
    box.surface_regions = [m.SurfaceRegion(
        name = 'top', wall_indices = [0, 1], surface_class = sc,
        initial_surface_releases = [m.InitialSurfaceRelease(complex = sp['sa'].inst(orientation = UP), number_to_release = 20)],
        initial_color = m.Color(red = 1, green = 0, blue = 0, alpha = 1))]
    model.add_geometry_object(box)

    model.add_reaction_rule(m.ReactionRule(
        name = 'a_to_b', reactants = [sp['a'].inst()], products = [sp['b'].inst()], fwd_rate = 1e4))
    model.add_reaction_rule(m.ReactionRule(
        name = 'c_d', rev_name = 'd_c', reactants = [sp['c'].inst()], products = [sp['d'].inst()],
        fwd_rate = 1e4, rev_rate = 1e4))

    for n, number in [('a', 100), ('c', 100), ('A', 50)]:
        model.add_release_site(m.ReleaseSite(
            name = 'rel_' + n, complex = sp[n].inst(), region = box, number_to_release = number))
    model.add_release_site(m.ReleaseSite(
        name = 'rel_o', complex = sp['o'].inst(), location = (2, 0, 0), number_to_release = 1))
    for n in ['a', 'b', 'c', 'd', 'sa', 'A']:
        model.add_count(m.Count(
            name = n, expression = m.CountTerm(species_pattern = sp[n].inst()),
            file_name = './react_data/seed_00001/' + n + '.dat'))
    return model


def run_stopped():
    model = build_model()
    model.initialize()
    model.schedule_checkpoint(iteration = SAVED, continue_simulation = False)
    model.run_iterations(TOTAL)
    model.end_simulation()


KEEPS = 'A resumed model keeps the checkpoint\'s time step, geometry, surface classes, surface grid ' \
        'density and species names.'
AFTER_LOAD = ' cannot be set after Model.load_checkpoint(). ' + KEEPS
NEW_RULE = 'To change a reaction of a resumed model, set its rate to 0 and add a new rule.'
RULE_ORDER = 'A resumed model keeps the checkpoint\'s reaction rules in their order, and new rules come ' \
             'after them. To switch a reaction off, set its rate to 0.'
CREATED_RATES = 'A resumed model builds the checkpoint\'s reaction rules with the rates they were created ' \
                'with, as the checkpoint\'s files create them.'


def other_box():
    return m.geometry_utils.create_box('box2', 0.2)


def other_surface_class(model):
    return m.SurfaceClass('sc2', type = m.SurfacePropertyType.REFLECTIVE,
                          affected_complex_pattern = model.find_species('b').inst())


# case: (the change, made between load_checkpoint() and initialize() unless the case's name
# starts with 'before_load_' or 'after_initialize_', the expected error or None when the change is
# accepted)
def cases(model):
    sp = model.find_species
    rule = model.find_reaction_rule
    box = model.find_geometry_object('box')
    top = box.surface_regions[0]
    sc = model.find_surface_class('sc')
    A = model.find_elementary_molecule_type('A')
    A_mol = sp('A(x~0)').elementary_molecules[0]
    return {
        # config (1A)
        'time_step': (lambda: setattr(model.config, 'time_step', 2e-6),
            "Value 'time_step' of Config" + AFTER_LOAD),
        'surface_grid_density': (lambda: setattr(model.config, 'surface_grid_density', 20000),
            "Value 'surface_grid_density' of Config" + AFTER_LOAD),
        'config_replaced': (lambda: setattr(model, 'config', m.Config()),
            'Value config of Model' + AFTER_LOAD),
        # geometry (1A)
        'add_geometry_object': (lambda: model.add_geometry_object(other_box()),
            'It is not possible to add GeometryObject after Model.load_checkpoint(). ' + KEEPS),
        'add_instantiation_with_geometry': (lambda: model.add_instantiation(m.Instantiation(geometry_objects = [other_box()])),
            'It is not possible to add GeometryObject after Model.load_checkpoint(). ' + KEEPS),
        'geometry_objects_replaced': (lambda: setattr(model, 'geometry_objects', [box]),
            'Value geometry_objects of Model' + AFTER_LOAD),
        'translate': (lambda: box.translate([0.1, 0, 0]),
            'Method translate cannot be called after Model.load_checkpoint(). ' + KEEPS),
        'geometry_object_name': (lambda: setattr(box, 'name', 'box3'),
            "Value 'name' of object with name box (class GeometryObject)" + AFTER_LOAD),
        'vertex_list': (lambda: setattr(box, 'vertex_list', [list(v) for v in box.vertex_list]),
            "Value 'vertex_list' of object with name box (class GeometryObject)" + AFTER_LOAD),
        'region_wall_indices': (lambda: setattr(top, 'wall_indices', [0, 1]),
            "Value 'wall_indices' of object with name top (class SurfaceRegion)" + AFTER_LOAD),
        'region_surface_class': (lambda: setattr(top, 'surface_class', sc),
            "Value 'surface_class' of object with name top (class SurfaceRegion)" + AFTER_LOAD),
        'initial_surface_release': (lambda: setattr(top.initial_surface_releases[0], 'number_to_release', 5),
            "Value 'number_to_release' of InitialSurfaceRelease" + AFTER_LOAD),
        'color': (lambda: setattr(top.initial_color, 'red', 0.5),
            "Value 'red' of Color" + AFTER_LOAD),
        # surface classes (1A, 5A)
        'surface_class_type': (lambda: setattr(sc, 'type', m.SurfacePropertyType.REFLECTIVE),
            "Value 'type' of object with name sc (class SurfaceClass)" + AFTER_LOAD),
        'surface_class_pattern': (lambda: setattr(sc, 'affected_complex_pattern', sp('b').inst()),
            "Value 'affected_complex_pattern' of object with name sc (class SurfaceClass)" + AFTER_LOAD),
        'add_surface_class': (lambda: model.add_surface_class(other_surface_class(model)),
            'It is not possible to add SurfaceClass after Model.load_checkpoint(). ' + KEEPS),
        'surface_classes_replaced': (lambda: setattr(model, 'surface_classes', [sc]),
            'Value surface_classes of Model' + AFTER_LOAD),
        'add_subsystem_with_surface_class': (
            lambda: model.add_subsystem(m.Subsystem(surface_classes = [other_surface_class(model)])),
            'It is not possible to add SurfaceClass after Model.load_checkpoint(). ' + KEEPS),
        # species names (1A)
        'species_name': (lambda: setattr(sp('a'), 'name', 'aa'),
            "Value 'name' of object with name a (class Species)" + AFTER_LOAD),
        'species_elementary_molecules': (lambda: setattr(sp('A(x~0)'), 'elementary_molecules', [A_mol]),
            "Value 'elementary_molecules' of object with name A(x~0) (class Species)" + AFTER_LOAD),
        'species_compartment_name': (lambda: setattr(sp('a'), 'compartment_name', 'CP'),
            "Value 'compartment_name' of object with name a (class Species)" + AFTER_LOAD),
        'molecule_type_name': (lambda: setattr(A, 'name', 'B'),
            "Value 'name' of object with name A (class ElementaryMoleculeType)" + AFTER_LOAD),
        'molecule_type_components': (lambda: setattr(A, 'components', list(A.components)),
            "Value 'components' of object with name A (class ElementaryMoleculeType)" + AFTER_LOAD),
        'component_type_states': (lambda: setattr(A.components[0], 'states', ['0', '1', '2']),
            "Value 'states' of object with name x (class ComponentType)" + AFTER_LOAD),
        'molecule_components': (lambda: setattr(A_mol, 'components', []),
            "Value 'components' of ElementaryMolecule" + AFTER_LOAD),
        'component_state': (lambda: setattr(A_mol.components[0], 'state', '1'),
            "Value 'state' of Component" + AFTER_LOAD),
        # the checkpoint's reaction rules (1A, 2A, 9A)
        'reactants': (lambda: setattr(rule('a_to_b'), 'reactants', [sp('c').inst()]),
            "Value 'reactants' of object with name a_to_b (class ReactionRule) cannot be set after "
            "Model.load_checkpoint(). " + NEW_RULE),
        'rev_rate_reversible': (lambda: setattr(rule('a_to_b'), 'rev_rate', 1e3),
            "Value 'rev_rate' of object with name a_to_b (class ReactionRule) cannot be set after "
            "Model.load_checkpoint(), because it would make the rule reversible. To add a reverse "
            "reaction to a resumed model, add a new rule."),
        'rev_rate_irreversible': (lambda: setattr(rule('c_d'), 'rev_rate', m.FLT_UNSET),
            "Value 'rev_rate' of object with name c_d (class ReactionRule) cannot be set after "
            "Model.load_checkpoint(), because it would make the rule irreversible. To switch the reverse "
            "reaction off, set its rate to 0."),
        'rule_removed': (lambda: setattr(model, 'reaction_rules', [rule('c_d')]),
            'ReactionRule a_to_b, which the model had at Model.load_checkpoint(), was removed or replaced. ' +
            RULE_ORDER),
        'rules_reordered': (lambda: setattr(model, 'reaction_rules', [rule('c_d'), rule('a_to_b')]),
            'ReactionRule a_to_b, which the model had at Model.load_checkpoint(), was moved. ' + RULE_ORDER),
        'rule_inserted_before': (lambda: setattr(model, 'reaction_rules', [m.ReactionRule(
                name = 'b_to_a', reactants = [sp('b').inst()], products = [sp('a').inst()], fwd_rate = 1e4),
                rule('a_to_b'), rule('c_d')]),
            'ReactionRule a_to_b, which the model had at Model.load_checkpoint(), was moved. ' + RULE_ORDER),
        # rev_rate set before load_checkpoint() by a script that builds the model itself, refused by
        # initialize() (3A of the third round)
        'before_load_rev_rate_reversible': (
            lambda: (setattr(rule('a_to_b'), 'rev_name', 'b_to_a'), setattr(rule('a_to_b'), 'rev_rate', 1e3)),
            'ReactionRule a_to_b was made reversible after it was created. ' + CREATED_RATES +
            ' Create it with its reverse rate.'),
        'before_load_rev_rate_irreversible': (lambda: setattr(rule('c_d'), 'rev_rate', m.FLT_UNSET),
            'ReactionRule c_d was made irreversible after it was created. ' + CREATED_RATES +
            ' Create it without its reverse rate.'),
        # edits in place, refused by initialize() (3A)
        'vertex_in_place': (lambda: box.vertex_list.__setitem__(0, [v * 1.01 for v in box.vertex_list[0]]),
            'The geometry of GeometryObject box was changed after Model.load_checkpoint(). ' + KEEPS),
        'region_walls_in_place': (lambda: top.wall_indices.append(2),
            'The geometry of GeometryObject box was changed after Model.load_checkpoint(). ' + KEEPS),
        'region_replaced_in_place': (
            lambda: box.surface_regions.__setitem__(0, m.SurfaceRegion(name = 'top', wall_indices = [0, 1])),
            'The geometry of GeometryObject box was changed after Model.load_checkpoint(). ' + KEEPS),
        'surface_class_properties_in_place': (lambda: sc.properties.append(m.SurfaceProperty(
                type = m.SurfacePropertyType.REFLECTIVE, affected_complex_pattern = sp('b').inst())),
            'The definition of SurfaceClass sc was changed after Model.load_checkpoint(). ' + KEEPS),
        'surface_class_pattern_in_place': (lambda: setattr(sc.affected_complex_pattern, 'orientation', UP),
            'The definition of SurfaceClass sc was changed after Model.load_checkpoint(). ' + KEEPS),
        'reactants_in_place': (lambda: rule('a_to_b').reactants.__setitem__(0, sp('c').inst()),
            'The reactants of ReactionRule a_to_b were changed after Model.load_checkpoint(). ' + NEW_RULE),
        # initial surface releases appended in place, in the geometry's checksum (4A of the third
        # round)
        'region_initial_surface_release_in_place': (lambda: top.initial_surface_releases.append(
                m.InitialSurfaceRelease(complex = sp('sa').inst(orientation = UP), number_to_release = 5)),
            'The geometry of GeometryObject box was changed after Model.load_checkpoint(). ' + KEEPS),
        'object_initial_surface_release_in_place': (lambda: box.initial_surface_releases.append(
                m.InitialSurfaceRelease(complex = sp('sa').inst(orientation = UP), number_to_release = 5)),
            'The geometry of GeometryObject box was changed after Model.load_checkpoint(). ' + KEEPS),
        # refused by initialize() and by the restore, as before step 5
        'new_count_on_checkpoint_file': (lambda: model.add_count(m.Count(
                name = 'c2', expression = m.CountTerm(species_pattern = sp('c').inst()),
                file_name = './react_data/seed_00001/a.dat')),
            'Checkpoint {dir} cannot be resumed: Count c2, which the checkpoint does not have, writes '
            './react_data/seed_00001/a.dat, which holds results of the checkpoint\'s counts. Give it '
            'another Count.file_name.'),
        'geometry_object_appended_in_place': (lambda: model.geometry_objects.append(other_box()),
            'Checkpoint file {dir}/simulation_state.bin does not match the model, it has 1 geometry objects '
            'and the model has 2.'),
        'molecule_outside_smaller_partition': (lambda: setattr(model.config, 'partition_dimension', 2.0),
            'Checkpoint file {dir}/simulation_state.bin does not match the model, volume molecule {o_id} is '
            'outside the partition.'),
        # allowed
        'D_of_molecule_type': (lambda: setattr(A, 'diffusion_constant_3d', 2e-6), None),
        'rev_rate_changed': (lambda: setattr(rule('c_d'), 'rev_rate', 2e4), None),
        'products': (lambda: setattr(rule('a_to_b'), 'products', [sp('d').inst()]), None),
        'add_instantiation_without_geometry': (lambda: model.add_instantiation(m.Instantiation(release_sites = [
                m.ReleaseSite(name = 'rel_b', complex = sp('b').inst(), region = box, number_to_release = 10,
                              release_time = 15e-6)])), None),
        'add_subsystem_without_surface_class': (
            lambda: model.add_subsystem(m.Subsystem(species = [m.Species(name = 'e', diffusion_constant_3d = 1e-6)])),
            None),
        'partition_larger': (lambda: setattr(model.config, 'partition_dimension', 12.0), None),
        # after initialize(), the messages of a model that did not load a checkpoint
        'after_initialize_time_step': (lambda: setattr(model.config, 'time_step', 2e-6),
            "Value 'time_step' of Config cannot be set after model is initialized."),
        'after_initialize_surface_class': (lambda: setattr(sc, 'type', m.SurfacePropertyType.REFLECTIVE),
            "Value 'type' of object with name sc (class SurfaceClass) cannot be set after model is initialized."),
    }


def child(case):
    model = build_model()
    before_load = case.startswith('before_load_')
    if before_load:
        cases(model)[case][0]()
    model.load_checkpoint(CHECKPOINT)
    make_change = cases(model)[case][0]
    try:
        if not before_load and not case.startswith('after_initialize_'):
            make_change()
        model.initialize()
        if case.startswith('after_initialize_'):
            make_change()
        model.run_iterations(TOTAL - SAVED)
        model.end_simulation()
    except RuntimeError as e:
        print('REFUSED: ' + str(e))
        sys.stdout.flush()
        # without the teardown of a simulation that a refusal stopped
        os._exit(0)
    print('NOT REFUSED')
    sys.stdout.flush()
    os._exit(0)


def run_child(args, cwd):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + cwd + ':\n' + res.stdout + res.stderr
    return res.stdout


if __name__ == '__main__':
    if '--stopped' in sys.argv:
        run_stopped()
        sys.exit(0)
    if '--case' in sys.argv:
        child(sys.argv[sys.argv.index('--case') + 1])

    this_file = os.path.abspath(__file__)
    shutil.rmtree('stopped', ignore_errors = True)
    os.makedirs('stopped')
    run_child([this_file, '--stopped'], 'stopped')
    assert os.path.isfile(os.path.join('stopped', CHECKPOINT, 'simulation_state.bin'))

    # the ID of the molecule o: the releases run in their order, a, c, A, then o
    o_id = 100 + 100 + 50 + 20

    all_cases = cases(build_model())
    cases_dir = os.path.abspath('cases')
    shutil.rmtree(cases_dir, ignore_errors = True)
    refused = 0
    for case, (_, expected) in all_cases.items():
        d = os.path.join(cases_dir, case)
        shutil.copytree('stopped', d)
        out = run_child([this_file, '--case', case], d)
        if expected is None:
            assert 'NOT REFUSED\n' in out, 'Case ' + case + ' was refused:\n' + out
            print('Accepted as expected: ' + case)
            continue
        # the child loads the checkpoint by its relative path
        expected = expected.format(dir = CHECKPOINT, o_id = o_id)
        assert 'REFUSED: ' + expected + '\n' in out, \
            'Case ' + case + ': expected\n  ' + expected + '\nbut the output was:\n' + out
        refused += 1
        print('Refused as expected: ' + case)

    print('Passed: ' + str(refused) + ' cases were refused with the expected error, ' +
          str(len(all_cases) - refused) + ' accepted.')
