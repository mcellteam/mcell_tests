#!/usr/bin/env python3

# A checkpoint saved inside one run_iterations() call, where no barrier falls, holds molecules
# already simulated past its time T, and a resume from it is still byte-identical; the same run
# split by two run_iterations() calls at T saves none, and its results after T differ (decision 1A
# of 2026-12-14). A custom time step or space step set on a resume applies from each molecule's
# next step (decision 2A of 2026-12-14; here and not in test 2733, whose counts of every iteration
# are barriers that cut every longer step).
#
# Volume and surface molecules, closed 1 um box, 60 iterations of 1 us, seed 1:
# - volume: 1,000 A -> B at 2e4 /s; 500 L, with a custom time step of 5 us, L -> M at 1e4 /s and
#   A + L -> A + M at 1e9 /M/s; B and M take the model's time step;
# - surface: 200 S on the box, with a custom time step of 5 us, S -> Q at 1e4 /s; Q takes the
#   model's time step.
# Counts and ASCII frames every 20 iterations, so the barriers are at 0, 20, 40 and 60, and none
# at T = 33: L and S step from 30 to 35.
#
# Runs, each in a child process and a folder of its own:
# - 'uninterrupted': one run_iterations(60), with checkpoints at 33 and 50 that continue;
# - 'stopped': stops at its checkpoint of 33, which saves the request for 50, and writes the
#   species of its molecules;
# - the test's folder: a copy of the outputs of 'stopped' that the checkpoint's own model.py
#   resumes; it must write the count files, frames and checkpoints of 'uninterrupted', byte for
#   byte;
# - 'split': run_iterations(33) and run_iterations(27), with the checkpoints of 'uninterrupted';
#   it writes the species of its molecules between the two calls;
# - 'split_resumed': as 'split', but stopping at 33, then resumed by its checkpoint's model.py;
#   it must write the files of 'split', byte for byte;
# - the cases 'unchanged', 'custom_time_step' and 'custom_space_step': copies of 'stopped' that
#   build_model() and Model.load_checkpoint() resume with the case's change to the molecule types
#   of L and S, and that stop at a checkpoint at 44.
# The molecule records of simulation_state.bin show:
# - in it_33 of 'uninterrupted', every L and every S past T: at 35, or, if its step ends at the
#   time of its pending unimolecular reaction, at that time; in it_33 of 'split', no molecule past T;
# - in it_44 of each case, every L and every S at the time of its next step, or of its pending
#   reaction if that comes first: its steps from 35 end at the barrier at 40, and its steps from
#   40 give 45 for 5 us, 46 for 3 us, and, for a custom space step, the time that the time step
#   libbng computes from it gives.
# The frames of 'split' at 40 and 60 differ from those of 'uninterrupted'. The tester compares
# the test folder's count files and last frame with ref_react_data_4 and ref_viz_data_4.

import sys
import os
import json
import math
import shutil
import struct
import subprocess
import filecmp

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TOTAL = 60
T = 33
LATER = 50  # a checkpoint after the resume
CASE_STOP = 44  # the cases stop at their checkpoint of this iteration
BARRIER = 40  # the barrier between T and CASE_STOP
CHECKPOINTS = os.path.join('checkpoints', 'seed_00001')
MOLECULES_AT_T = 'molecules_at_T.json'

D_L = 1e-6  # cm^2/s
D_S = 1e-7
CUSTOM_SPACE_STEP = {'L': 0.042, 'S': 0.0105}  # um


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = TOTAL

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    sp = {
        'A': m.Species(name = 'A', diffusion_constant_3d = 1e-6),
        'B': m.Species(name = 'B', diffusion_constant_3d = 1e-6),
        'L': m.Species(name = 'L', diffusion_constant_3d = D_L, custom_time_step = 5e-6),
        'M': m.Species(name = 'M', diffusion_constant_3d = 1e-6),
        'S': m.Species(name = 'S', diffusion_constant_2d = D_S, custom_time_step = 5e-6),
        'Q': m.Species(name = 'Q', diffusion_constant_2d = 1e-7),
    }
    for s in sp.values():
        model.add_species(s)

    up = m.Orientation.UP
    for name, reactants, products, rate in [
            ('rxn_ab', [sp['A'].inst()], [sp['B'].inst()], 2e4),
            ('rxn_lm', [sp['L'].inst()], [sp['M'].inst()], 1e4),
            ('rxn_alm', [sp['A'].inst(), sp['L'].inst()], [sp['A'].inst(), sp['M'].inst()], 1e9),
            ('rxn_sq', [sp['S'].inst(orientation = up)], [sp['Q'].inst(orientation = up)], 1e4)]:
        model.add_reaction_rule(m.ReactionRule(
            name = name, reactants = reactants, products = products, fwd_rate = rate))

    for n, number, orientation in [('A', 1000, m.Orientation.DEFAULT), ('L', 500, m.Orientation.DEFAULT),
                                   ('S', 200, up)]:
        model.add_release_site(m.ReleaseSite(
            name = 'rel_' + n, complex = sp[n].inst(orientation = orientation), region = box,
            number_to_release = number))

    for n in sp:
        model.add_count(m.Count(
            name = n, expression = m.CountTerm(species_pattern = sp[n].inst()),
            file_name = './react_data/seed_00001/' + n + '.dat', every_n_timesteps = 20))
    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './viz_data/seed_00001/Scene', every_n_timesteps = 20))
    return model


# the species ID and name of each molecule, by its ID
def molecule_species(model):
    res = {}
    for i in model.get_molecule_ids():
        species_id = model.get_molecule(i).species_id
        res[i] = (species_id, model.get_species_name(species_id))
    return res


def write_molecule_species(model, file_name):
    with open(file_name, 'w') as f:
        json.dump({str(i): v for i, v in molecule_species(model).items()}, f)


def read_molecule_species(file_name):
    with open(file_name) as f:
        return {int(i): tuple(v) for i, v in json.load(f).items()}


def run_mode(mode):
    model = build_model()
    model.initialize()
    model.schedule_checkpoint(iteration = T, continue_simulation = mode in ['uninterrupted', 'split'])
    model.schedule_checkpoint(iteration = LATER, continue_simulation = True)
    if mode in ['split', 'split_stopped']:
        model.run_iterations(T)
        if mode == 'split':
            write_molecule_species(model, MOLECULES_AT_T)
        model.run_iterations(TOTAL - T)
    else:
        model.run_iterations(TOTAL)
        if mode == 'stopped':
            write_molecule_species(model, MOLECULES_AT_T)
    model.end_simulation()


# ---- the molecule records of simulation_state.bin ----

# checkpoint_state.cpp, store_molecule: id, species_id, flags, subpart_or_tile_index,
# diffusion_time, unimol_rxn_time, birthday, pos (3), geometry_object_index, wall_in_object,
# orientation, counted_volume_index, checkpoint_flags; in the byte order of the platform
RECORD = struct.Struct('=IIIIddddddIIiII')
DEFUNCT = 1 << 15  # MOLECULE_FLAG_DEFUNCT, molecule.h


# the molecules that are not defunct: their records are the file's last section, after the
# checksums of the checkpoint's Python files, whose last entry is model.py's (its name, its size
# and its XXH64), and before the trailer of 8 bytes (checkpoint_state.hpp)
def molecule_records(checkpoint_dir):
    with open(os.path.join(checkpoint_dir, 'simulation_state.bin'), 'rb') as f:
        data = f.read()
    name = b'model.py'
    entry = struct.pack('=I', len(name)) + name + \
        struct.pack('=Q', os.path.getsize(os.path.join(checkpoint_dir, 'model.py')))
    pos = data.rfind(entry)
    assert pos >= 0, checkpoint_dir + ': no checksum of model.py found'
    pos += len(entry) + 8
    n = struct.unpack_from('=Q', data, pos)[0]
    pos += 8
    assert pos + n * RECORD.size + 8 == len(data), checkpoint_dir + ': ' + str(n) + ' records do not end the file'
    res = {}
    for k in range(n):
        f = RECORD.unpack_from(data, pos + k * RECORD.size)
        if not f[2] & DEFUNCT:
            res[f[0]] = {'species_id': f[1], 'diffusion_time': f[4], 'unimol_rxn_time': f[5]}
    return res


# the records of the molecules of a species; their IDs and species must be those of the model's
# molecules at the save
def records_of(records, molecules, species):
    assert set(records) == set(molecules) and \
        all(records[i]['species_id'] == molecules[i][0] for i in molecules), 'the records are not the molecules'
    return [records[i] for i in molecules if molecules[i][1] == species]


# every molecule's next step is at the time, or earlier at the time of its pending unimolecular
# reaction, at which get_max_time (diffuse_react_event.cpp) ends its step; returns how many are at
# the time
def check_next_steps(rs, time, what):
    at_time = [r for r in rs if abs(r['diffusion_time'] - time) < 1e-9]
    cut = [r for r in rs if r['diffusion_time'] < time and abs(r['diffusion_time'] - r['unimol_rxn_time']) < 1e-9]
    assert at_time and len(at_time) + len(cut) == len(rs), \
        what + ': ' + str(sorted(set(r['diffusion_time'] for r in rs if r not in at_time + cut))) + \
        ' are neither at ' + str(time) + ' nor at their reaction'
    return len(at_time)


# ---- the cases ----

def mol_type(model, name):
    return model.find_species(name).elementary_molecules[0].elementary_molecule_type


def change(model, case):
    if case == 'unchanged':
        pass
    elif case == 'custom_time_step':
        for n in ['L', 'S']:
            mol_type(model, n).custom_time_step = 3e-6
    elif case == 'custom_space_step':
        # a custom time step that is set wins over the space step (bng_converter.cpp)
        for n in ['L', 'S']:
            mol_type(model, n).custom_time_step = m.FLT_UNSET
            mol_type(model, n).custom_space_step = CUSTOM_SPACE_STEP[n]
    else:
        assert False, case


# in time steps of 1 us: the custom time step, or the time step that libbng computes from the
# custom space step, get_space_and_time_step (elem_mol_type.cpp)
def time_step(case, species):
    if case == 'unchanged':
        return 5
    if case == 'custom_time_step':
        return 3
    space_step = CUSTOM_SPACE_STEP[species]
    if species == 'S':
        return space_step * space_step / (math.pi * 1.0e8 * D_S * 1e-6)
    return space_step * space_step * math.pi / (16.0 * 1.0e8 * D_L * 1e-6)


# the time of the next step at the checkpoint of CASE_STOP: the steps from 35 end at the barrier,
# and those from the barrier on go past CASE_STOP
def next_step_time(ts):
    return BARRIER + math.ceil((CASE_STOP - BARRIER) / ts) * ts


def run_case(case):
    model = build_model()
    model.load_checkpoint(os.path.join(CHECKPOINTS, 'it_' + str(T)))
    change(model, case)
    model.initialize()
    model.schedule_checkpoint(iteration = CASE_STOP, continue_simulation = False)
    model.run_iterations(TOTAL - T)
    molecules = molecule_species(model)
    model.end_simulation()

    records = molecule_records(os.path.join(CHECKPOINTS, 'it_' + str(CASE_STOP)))
    for n in ['L', 'S']:
        rs = records_of(records, molecules, n)
        check_next_steps(rs, next_step_time(time_step(case, n)), case + ', ' + n)


CASES = ['unchanged', 'custom_time_step', 'custom_space_step']


# ---- as in tests 2710-2715 ----

def run_child(args, cwd):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + cwd + ':\n' + res.stdout + res.stderr


def output_files(root):
    # count, visualization and checkpoint files, without the bytecode Python writes on import
    res = set()
    for sub in ['react_data', 'viz_data', 'checkpoints']:
        for d, dirs, files in os.walk(os.path.join(root, sub)):
            dirs[:] = [x for x in dirs if x != '__pycache__']
            res.update(os.path.relpath(os.path.join(d, f), root) for f in files)
    return res


def compare_runs(expected_dir, resumed_dir):
    files_e = output_files(expected_dir)
    files_r = output_files(resumed_dir)
    assert files_e == files_r, \
        'The runs wrote different files.\nOnly ' + expected_dir + ': ' + str(sorted(files_e - files_r)) + \
        '\nOnly ' + resumed_dir + ': ' + str(sorted(files_r - files_e))
    differ = [f for f in sorted(files_e)
              if not filecmp.cmp(os.path.join(expected_dir, f), os.path.join(resumed_dir, f), shallow = False)]
    assert not differ, 'Files of ' + resumed_dir + ' that differ from those of ' + expected_dir + ':\n' + '\n'.join(differ)
    return len(files_e)


def same_file(f, dir_1, dir_2):
    return filecmp.cmp(os.path.join(dir_1, f), os.path.join(dir_2, f), shallow = False)


if __name__ == '__main__':
    if '--mode' in sys.argv:
        run_mode(sys.argv[sys.argv.index('--mode') + 1])
        sys.exit(0)
    if '--case' in sys.argv:
        run_case(sys.argv[sys.argv.index('--case') + 1])
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    for d in ['uninterrupted', 'stopped', 'split', 'split_resumed', 'cases', 'react_data', 'viz_data', 'checkpoints']:
        shutil.rmtree(d, ignore_errors = True)
    for mode, d in [('uninterrupted', 'uninterrupted'), ('stopped', 'stopped'), ('split', 'split'),
                    ('split_stopped', 'split_resumed')]:
        os.makedirs(d)
        run_child([this_file, '--mode', mode], d)

    # the resumes through the checkpoints' own model.py
    for sub in ['react_data', 'viz_data', 'checkpoints']:
        shutil.copytree(os.path.join('stopped', sub), sub)
    resume = os.path.join(CHECKPOINTS, 'it_' + str(T), 'model.py')
    run_child([resume], '.')
    n = compare_runs('uninterrupted', '.')
    run_child([resume], 'split_resumed')
    compare_runs('split', 'split_resumed')
    print('The resumes wrote the ' + str(n) + ' count, visualization and checkpoint files of the runs they resumed.')

    # it_33 of the one-call run holds every L and every S past T, that of the split run no molecule past T
    checkpoint_t = os.path.join(CHECKPOINTS, 'it_' + str(T))
    records = molecule_records(os.path.join('uninterrupted', checkpoint_t))
    molecules = read_molecule_species(os.path.join('stopped', MOLECULES_AT_T))
    for n in ['L', 'S']:
        rs = records_of(records, molecules, n)
        assert all(r['diffusion_time'] > T + 1e-9 for r in rs), n + ' at T or before'
        at_35 = check_next_steps(rs, 35, n)
        print(n + ': ' + str(len(rs)) + ' past T, ' + str(at_35) + ' of them at 35.')
    past_t = sorted(set(molecules[i][1] for i, r in records.items() if r['diffusion_time'] > T + 1e-9))
    records_split = molecule_records(os.path.join('split', checkpoint_t))
    assert records_of(records_split, read_molecule_species(os.path.join('split', MOLECULES_AT_T)), 'L') and \
        all(r['diffusion_time'] <= T + 1e-9 for r in records_split.values()), \
        'split: ' + str(max(r['diffusion_time'] for r in records_split.values()))
    print('it_33 of uninterrupted holds molecules of ' + ', '.join(past_t) + ' past T, that of split none.')

    # the split run: the same up to T, other positions after it
    viz = os.path.join('viz_data', 'seed_00001')
    for it, same in [(0, True), (20, True), (40, False), (60, False)]:
        f = os.path.join(viz, 'Scene.ascii.' + '%02d' % it + '.dat')
        assert same_file(f, 'uninterrupted', 'split') == same, f + (' differs' if same else ' is the same')
    print('The frames of split differ from those of uninterrupted from 40 on.')

    cases_dir = os.path.abspath('cases')
    for case in CASES:
        d = os.path.join(cases_dir, case)
        shutil.copytree('stopped', d)
        run_child([this_file, '--case', case], d)
        print('Case ' + case + ' passed.')

    print('Passed.')
