#!/usr/bin/env python3

# Model.load_checkpoint(), and Model.initialize() of a model that loaded a checkpoint, refuse a
# checkpoint they cannot resume exactly, with an error that names the problem:
# - load_checkpoint(): a call after initialize(), a second call, a folder without
#   simulation_state.bin, a checkpoint in the older format, a file that is not a state file, a
#   file saved with the other byte order, another format version, version 1 (saved before the
#   sizes of count files were recorded), version 2 (saved before the checkpoint requests not saved
#   yet were recorded), a file that ends too early, a file one byte too short or too long, a file
#   whose contents do not match its checksum, a checkpoint whose model.py and subsystem.py were
#   edited, one whose geometry.py is missing, and a checkpoint saved after vertices were moved;
# - initialize(): a model with another time step, another length unit, a species fewer, its
#   species defined in another order, a geometry object renamed, or a count fewer.
#
# Volume molecules only: 100 A -> B in a closed 1 um box, 10 iterations of 1 us. The original run
# saves a checkpoint at iteration 5, then moves a vertex of the box and saves another at
# iteration 10. Each case copies a checkpoint, changes the copy, and runs in a child process
# that builds the model as build_model() does with the case's changes. The child runs in an
# empty folder of its own, so that the original run's count files and run report, which say
# that it finished past iteration 5, don't refuse the resume before the case's own check.

import sys
import os
import shutil
import struct
import subprocess

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

STATE_FILE = 'simulation_state.bin'


def build_model(time_step = 1e-6, surface_grid_density = 10000, species_names = 'ABC',
                box_name = 'box', count_names = 'AB'):
    model = m.Model()
    model.config.time_step = time_step
    model.config.surface_grid_density = surface_grid_density
    model.config.seed = 1
    model.config.total_iterations = 10

    for n in species_names:
        model.add_species(m.Species(name = n, diffusion_constant_3d = 1e-6))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_ab', reactants = [model.find_species('A').inst()],
        products = [model.find_species('B').inst()], fwd_rate = 1e5))

    box = m.geometry_utils.create_box(box_name, 1.0)
    model.add_geometry_object(box)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_A', complex = model.find_species('A').inst(), region = box, number_to_release = 100))
    for n in count_names:
        model.add_count(m.Count(
            name = n, expression = m.CountTerm(species_pattern = model.find_species(n).inst()),
            file_name = './react_data/seed_00001/' + n + '.dat', every_n_timesteps = 1))
    return model


# case: (checkpoint, change of the copy, action, arguments of build_model, expected error)
# in the expected error, {dir} is the copy and {file} its state file; {size} and {full_size} are
# the sizes of the changed and the original state file
CASES = {
    'after_initialize': ('first', None, 'initialize_then_load', {},
        'Model.load_checkpoint() cannot be called after model is initialized.'),
    'second_call': ('first', None, 'load_twice', {},
        'Model.load_checkpoint() can be called only once.'),
    'no_state_file': ('first', 'remove', 'load', {},
        'Directory {dir} is not a checkpoint, it has no simulation_state.bin.'),
    'older_format': ('first', 'older_format', 'load', {},
        'Checkpoint {dir} was saved in the older format, without simulation_state.bin. '
        'Resume it by running its own model.py.'),
    'not_a_state_file': ('first', 'magic', 'load', {},
        'File {file} is not an MCell checkpoint state file.'),
    'other_byte_order': ('first', 'byte_order', 'load', {},
        'Checkpoint file {file} was saved on a platform with the other byte order, '
        'it cannot be resumed on this one.'),
    'other_version': ('first', 'version', 'load', {},
        'Checkpoint file {file} has format version 4, this MCell reads version 3.'),
    'version_1': ('first', 'version_1', 'load', {},
        'Checkpoint file {file} has format version 1, this MCell reads version 3.'),
    'version_2': ('first', 'version_2', 'load', {},
        'Checkpoint file {file} has format version 2, this MCell reads version 3.'),
    'ends_too_early': ('first', 'truncate_header', 'load', {},
        'Checkpoint file {file} is incomplete or damaged, it ends too early.'),
    'byte_missing': ('first', 'truncate_1', 'load', {},
        'Checkpoint file {file} is incomplete or damaged, it has {size} bytes instead of {full_size}.'),
    'byte_added': ('first', 'append_1', 'load', {},
        'Checkpoint file {file} is incomplete or damaged, it has {size} bytes instead of {full_size}.'),
    'damaged': ('first', 'flip_molecule_byte', 'load', {},
        'Checkpoint file {file} is damaged, its contents do not match the checksum saved with it.'),
    'files_edited': ('first', 'edit_files', 'load', {},
        'Checkpoint {dir} was modified after it was saved, changed files: model.py, subsystem.py. '
        'A modified checkpoint cannot be resumed, undo the edits. Any change to the resumed model '
        'must be made in customization.py, through custom_resume_and_run.'),
    'file_missing': ('first', 'remove_geometry', 'load', {},
        'Checkpoint {dir} was modified after it was saved, changed files: geometry.py (missing). '
        'A modified checkpoint cannot be resumed, undo the edits. Any change to the resumed model '
        'must be made in customization.py, through custom_resume_and_run.'),
    'vertices_moved': ('second', None, 'load', {},
        'Checkpoint {dir} cannot be resumed, vertices of its geometry were moved during the run, '
        'and checkpoints do not save moved geometry.'),
    'other_time_step': ('first', None, 'load_and_initialize', {'time_step': 2e-6},
        'Checkpoint file {file} does not match the model, its time step is 1e-06 s and the model\'s is 2e-06 s.'),
    'other_length_unit': ('first', None, 'load_and_initialize', {'surface_grid_density': 40000},
        'Checkpoint file {file} does not match the model, its length unit, 1/sqrt(surface_grid_density), '
        'is 0.01 um and the model\'s is 0.005 um.'),
    'species_fewer': ('first', None, 'load_and_initialize', {'species_names': 'AB'},
        'Checkpoint file {file} does not match the model, the model does not define its species C.'),
    'species_order': ('first', None, 'load_and_initialize', {'species_names': 'BAC'},
        'Checkpoint file {file} does not match the model, species ID 3 is A in it and B in the model.'),
    'object_renamed': ('first', None, 'load_and_initialize', {'box_name': 'box2'},
        'Checkpoint file {file} does not match the model, the model has no geometry object box.'),
    'count_fewer': ('first', None, 'load_and_initialize', {'count_names': 'A'},
        'Checkpoint file {file} does not match the model, it has 2 counts and the model has 1.'),
}


def change_copy(change, d):
    state_file = os.path.join(d, STATE_FILE)
    if change == 'remove':
        os.remove(state_file)
    elif change == 'older_format':
        os.remove(state_file)
        open(os.path.join(d, 'simulation_state.py'), 'w').close()
    elif change in ['magic', 'byte_order', 'version', 'version_1', 'version_2']:
        # header: 8 bytes magic, u32 format version, u32 byte-order mark 0x01020304
        offset, data = {
            'magic': (0, b'NOTMCELL'),
            'byte_order': (12, struct.pack('<I', 0x04030201)),
            'version': (8, struct.pack('<I', 4)),
            'version_1': (8, struct.pack('<I', 1)),
            'version_2': (8, struct.pack('<I', 2))}[change]
        with open(state_file, 'r+b') as f:
            f.seek(offset)
            f.write(data)
    elif change == 'flip_molecule_byte':
        # the file ends with the molecules and an 8-byte checksum, flip the last byte of the
        # last molecule
        with open(state_file, 'r+b') as f:
            f.seek(-9, os.SEEK_END)
            b = f.read(1)
            f.seek(-9, os.SEEK_END)
            f.write(bytes([b[0] ^ 0xFF]))
    elif change == 'edit_files':
        for name in ['subsystem.py', 'model.py']:
            with open(os.path.join(d, name), 'a') as f:
                f.write('\n# edited\n')
    elif change == 'remove_geometry':
        os.remove(os.path.join(d, 'geometry.py'))
    elif change == 'truncate_header':
        os.truncate(state_file, 40)
    elif change == 'truncate_1':
        os.truncate(state_file, os.path.getsize(state_file) - 1)
    elif change == 'append_1':
        with open(state_file, 'ab') as f:
            f.write(b'\0')
    else:
        assert change is None


def child(case, d):
    action, kwargs = CASES[case][2], CASES[case][3]
    model = build_model(**kwargs)
    try:
        if action == 'initialize_then_load':
            model.initialize()
            model.load_checkpoint(d)
        elif action == 'load_twice':
            model.load_checkpoint(d)
            model.load_checkpoint(d)
        elif action == 'load':
            model.load_checkpoint(d)
        else:
            model.load_checkpoint(d)
            model.initialize()
    except RuntimeError as e:
        print('REFUSED: ' + str(e))
        sys.exit(0)
    print('NOT REFUSED')
    sys.exit(1)


if __name__ == '__main__':
    if '--case' in sys.argv:
        i = sys.argv.index('--case')
        child(sys.argv[i + 1], sys.argv[i + 2])

    # the original run
    model = build_model()
    model.initialize()
    model.run_iterations(5)
    model.save_checkpoint()
    first = m.run_utils.get_last_checkpoint_dir(1)
    box = model.find_geometry_object('box')
    model.add_vertex_move(box, 0, [0.01, 0, 0])
    model.apply_vertex_moves()
    model.run_iterations(5)
    model.save_checkpoint()
    second = m.run_utils.get_last_checkpoint_dir(1)
    model.end_simulation()
    assert first and second and first != second, 'The original run did not save two checkpoints'
    full_size = os.path.getsize(os.path.join(first, STATE_FILE))

    this_file = os.path.abspath(__file__)
    for case, (source, change, _, _, expected) in CASES.items():
        d = os.path.abspath(os.path.join('cases', case))
        shutil.rmtree(d, ignore_errors = True)
        shutil.copytree(first if source == 'first' else second, d)
        change_copy(change, d)
        state_file = os.path.join(d, STATE_FILE)
        size = os.path.getsize(state_file) if os.path.exists(state_file) else 0
        expected = expected.format(dir = d, file = state_file, size = size, full_size = full_size)

        run_dir = os.path.abspath(os.path.join('cases', case + '_run'))
        shutil.rmtree(run_dir, ignore_errors = True)
        os.makedirs(run_dir)
        res = subprocess.run([sys.executable, this_file, '--case', case, d], capture_output = True, text = True,
                             cwd = run_dir)
        out = res.stdout + res.stderr
        assert res.returncode == 0, 'Case ' + case + ' was not refused:\n' + out
        assert 'REFUSED: ' + expected + '\n' in out, \
            'Case ' + case + ': expected\n  ' + expected + '\nbut the output was:\n' + out
        print('Refused as expected: ' + case)

    print('Passed: all ' + str(len(CASES)) + ' cases were refused with the expected error.')
