#!/usr/bin/env python3

# A run killed after save-and-continue checkpoints resumes exactly: every checkpoint holds the
# count files' rows before its iteration, and a resume cuts the files back to them and deletes
# the frames from its iteration on, which the killed run wrote. A count file that is missing at
# the resume is written again from the checkpoint's iteration, a .gdat file with its header.
#
# Volume molecules only: 1,000 A -> B + X, X -> 0, B + B -> C in a closed 1 um box, 20
# iterations of 1 us. Counts of A, B, X and C every iteration, each in a .dat file, and of A and
# B in one .gdat file; ASCII frames every iteration. Before the run, the model asks for
# checkpoints at iterations 10 and 13, both continuing the simulation.
# The model runs in child processes, each in its own folder:
# - 'uninterrupted': runs to the end and calls Model.end_simulation();
# - 'killed': a reaction callback kills the process with SIGKILL at the first reaction of
#   iteration 15, after both checkpoints were saved;
# - copies of 'killed', each resumed through a checkpoint's own model.py:
#   - 'resumed_10' from iteration 10, whose count files are longer than at the save of 10;
#   - 'resumed_13' from iteration 13;
#   - 'missing_10' from iteration 10, after the .gdat file and C.dat were deleted;
#   - 'partial_10' from iteration 10 by this script, through Model.load_checkpoint, simulating
#     only iterations 10 to 12.
# The resumed runs must leave the uninterrupted run's count files and frames, byte for byte,
# and the checkpoint of iteration 13 that 'resumed_10' saves again must be the uninterrupted
# run's. 'missing_10' must write the rows from iteration 10 on. 'partial_10' must leave the
# uninterrupted run's rows and frames of iterations 0 to 12 only: the killed run's frames 13 and
# 14 are deleted.

import sys
import os
import shutil
import signal
import subprocess
import filecmp

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TIME_STEP = 1e-6
TOTAL = 20
CHECKPOINTS_AT = [10, 13]
KILLED_AT = 15
CHECKPOINTS = os.path.join('checkpoints', 'seed_00001')
GDAT = os.path.join('react_data', 'seed_00001', 'AB.gdat')
DAT_C = os.path.join('react_data', 'seed_00001', 'C.dat')


def build_model():
    model = m.Model()
    model.config.time_step = TIME_STEP
    model.config.seed = 1
    model.config.total_iterations = TOTAL

    sp = {n: m.Species(name = n, diffusion_constant_3d = 1e-6) for n in 'ABXC'}
    for s in sp.values():
        model.add_species(s)
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_abx', reactants = [sp['A'].inst()], products = [sp['B'].inst(), sp['X'].inst()],
        fwd_rate = 2e4))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_x', reactants = [sp['X'].inst()], products = [], fwd_rate = 1e8))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_bb', reactants = [sp['B'].inst(), sp['B'].inst()], products = [sp['C'].inst()],
        fwd_rate = 1e9))

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_A', complex = sp['A'].inst(), region = box, number_to_release = 1000))

    for n in 'ABXC':
        model.add_count(m.Count(
            name = n, expression = m.CountTerm(species_pattern = sp[n].inst()),
            file_name = './react_data/seed_00001/' + n + '.dat', every_n_timesteps = 1))
    for n in 'AB':
        model.add_count(m.Count(
            name = n + '_gdat', expression = m.CountTerm(species_pattern = sp[n].inst()),
            file_name = './' + GDAT, output_format = m.CountOutputFormat.GDAT, every_n_timesteps = 1))

    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './viz_data/seed_00001/Scene', every_n_timesteps = 1))
    return model


def kill_at_iteration(info, context):
    if info.time >= KILLED_AT * TIME_STEP - TIME_STEP / 2:
        os.kill(os.getpid(), signal.SIGKILL)


def run(killed):
    model = build_model()
    model.initialize()
    if killed:
        model.register_reaction_callback(kill_at_iteration, {}, model.find_reaction_rule('rxn_abx'))
    for it in CHECKPOINTS_AT:
        model.schedule_checkpoint(iteration = it, continue_simulation = True)
    model.run_iterations(TOTAL)
    model.end_simulation()


# a hand-written resume, which ends after the iteration 'last'
def resume_to(checkpoint, last):
    model = build_model()
    model.load_checkpoint(checkpoint)
    model.initialize()
    model.run_iterations(last - model.config.initial_iteration)
    # simulates nothing more, writes the counts and frame of iteration 'last'
    model.end_simulation()


def run_child(args, cwd, expected_returncode = 0):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    assert res.returncode == expected_returncode, \
        ' '.join(args) + ' in ' + cwd + ' returned ' + str(res.returncode) + ' instead of ' + \
        str(expected_returncode) + ':\n' + res.stdout + res.stderr
    return res.stdout


def files_under(root, sub):
    res = set()
    for d, dirs, files in os.walk(os.path.join(root, sub)):
        dirs[:] = [x for x in dirs if x != '__pycache__']
        res.update(os.path.relpath(os.path.join(d, f), root) for f in files)
    return res


def frame_iteration(path):
    # Scene.ascii.<iteration>.dat
    return int(os.path.basename(path).split('.')[-2])


def read_rows(path):
    with open(path, 'rb') as f:
        return f.read().splitlines(keepends = True)


def assert_same_files(resumed, sub, files = None):
    files_u = files_under('uninterrupted', sub)
    files_r = files_under(resumed, sub)
    if files is not None:
        files_u = {f for f in files_u if f in files}
        files_r = {f for f in files_r if f in files}
    assert files_u == files_r, \
        resumed + ' has other files in ' + sub + '.\nOnly uninterrupted: ' + str(sorted(files_u - files_r)) + \
        '\nOnly resumed: ' + str(sorted(files_r - files_u))
    differ = [f for f in sorted(files_u)
              if not filecmp.cmp(os.path.join('uninterrupted', f), os.path.join(resumed, f), shallow = False)]
    assert not differ, 'Files of ' + resumed + ' that differ from the uninterrupted run:\n' + '\n'.join(differ)
    return len(files_u)


def resume(name, iteration, delete = []):
    shutil.rmtree(name, ignore_errors = True)
    shutil.copytree('killed', name)
    for f in delete:
        os.remove(os.path.join(name, f))
    model_py = os.path.abspath(os.path.join(name, CHECKPOINTS, 'it_' + str(iteration), 'model.py'))
    run_child([model_py], name)


if __name__ == '__main__':
    if '--uninterrupted' in sys.argv:
        run(False)
        sys.exit(0)
    if '--killed' in sys.argv:
        run(True)
        sys.exit(0)
    if '--resume-to' in sys.argv:
        i = sys.argv.index('--resume-to')
        resume_to(sys.argv[i + 1], int(sys.argv[i + 2]))
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    for name in ['uninterrupted', 'killed']:
        shutil.rmtree(name, ignore_errors = True)
        os.makedirs(name)
    run_child([this_file, '--uninterrupted'], 'uninterrupted')
    run_child([this_file, '--killed'], 'killed', -signal.SIGKILL)

    # the killed run saved both checkpoints and wrote rows and frames past the first one
    saved = sorted(os.listdir(os.path.join('killed', CHECKPOINTS)))
    assert saved == ['it_' + str(it) for it in CHECKPOINTS_AT], 'The killed run saved ' + str(saved)
    rows_k = read_rows(os.path.join('killed', DAT_C))
    assert len(rows_k) == CHECKPOINTS_AT[1], \
        'The killed run\'s C.dat has ' + str(len(rows_k)) + ' rows instead of the ' + str(CHECKPOINTS_AT[1]) + \
        ' that the save of iteration ' + str(CHECKPOINTS_AT[1]) + ' wrote'
    frames_k = [frame_iteration(f) for f in files_under('killed', 'viz_data')]
    assert max(frames_k) >= CHECKPOINTS_AT[1], 'The killed run wrote frames only up to ' + str(max(frames_k))

    n = 0
    # all count files and frames; the checkpoint of iteration 13, which the resumed run saves again
    resume('resumed_10', CHECKPOINTS_AT[0])
    n += assert_same_files('resumed_10', 'react_data')
    n += assert_same_files('resumed_10', 'viz_data')
    n += assert_same_files('resumed_10', os.path.join(CHECKPOINTS, 'it_' + str(CHECKPOINTS_AT[1])))
    assert not [d for d in os.listdir(os.path.join('resumed_10', CHECKPOINTS)) if d.startswith('.')], \
        'Temporary folders were left in ' + os.path.join('resumed_10', CHECKPOINTS)

    resume('resumed_13', CHECKPOINTS_AT[1])
    n += assert_same_files('resumed_13', 'react_data')
    n += assert_same_files('resumed_13', 'viz_data')

    # the deleted files are written again from iteration 10 on, the .gdat file with its header;
    # the other files are as in the uninterrupted run
    resume('missing_10', CHECKPOINTS_AT[0], [GDAT, DAT_C])
    others = files_under('uninterrupted', 'react_data') - {GDAT, DAT_C}
    n += assert_same_files('missing_10', 'react_data', others)
    n += assert_same_files('missing_10', 'viz_data')
    first = CHECKPOINTS_AT[0]
    rows_u = read_rows(os.path.join('uninterrupted', GDAT))
    rows_m = read_rows(os.path.join('missing_10', GDAT))
    assert rows_u[0].startswith(b'#') and rows_m == [rows_u[0]] + rows_u[1 + first:], \
        GDAT + ' written again by the resumed run is not the header and the rows from iteration ' + \
        str(first) + ' on of the uninterrupted run'
    rows_u = read_rows(os.path.join('uninterrupted', DAT_C))
    rows_m = read_rows(os.path.join('missing_10', DAT_C))
    assert rows_m == rows_u[first:], \
        DAT_C + ' written again by the resumed run is not the rows from iteration ' + str(first) + \
        ' on of the uninterrupted run'
    n += 2

    # only the rows and frames of iterations 0 to 12
    last = 12
    shutil.rmtree('partial_10', ignore_errors = True)
    shutil.copytree('killed', 'partial_10')
    run_child([this_file, '--resume-to', os.path.abspath(os.path.join('partial_10', CHECKPOINTS, 'it_10')), str(last)],
              'partial_10')
    frames_u = {f for f in files_under('uninterrupted', 'viz_data') if frame_iteration(f) <= last}
    n += assert_same_files('partial_10', 'viz_data', frames_u)
    assert files_under('partial_10', 'viz_data') == frames_u, \
        'partial_10 has frames after iteration ' + str(last) + ': ' + \
        str(sorted(files_under('partial_10', 'viz_data') - frames_u))
    for f in sorted(files_under('uninterrupted', 'react_data')):
        rows_u = read_rows(os.path.join('uninterrupted', f))
        header = 1 if f.endswith('.gdat') else 0
        assert read_rows(os.path.join('partial_10', f)) == rows_u[:header + last + 1], \
            f + ' of partial_10 is not the uninterrupted run\'s rows of iterations 0 to ' + str(last)
        n += 1

    print('Passed: the runs resumed after the kill left ' + str(n) + ' files as the uninterrupted run did.')
