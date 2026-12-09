#!/usr/bin/env python3

# A resume with another seed than the checkpoint's (decisions 13A, 14A and 15B of 2026-12-08, and
# 5B of their third round):
# - initialize() prints that the random number generators start from the new seed, as in a run
#   from the start;
# - the restored molecules' unimolecular reaction times, drawn with seed 1, are drawn again, each
#   at the molecule's next step, so the counts after T differ from seed 1's; molecules that don't
#   diffuse and wait for their reaction get their new times at T;
# - the checkpoint's count files and frames go into the new seed's folders: the folder seed_00001
#   in their names becomes seed_00002, also in the Count and VizOutput objects, so the new seed's
#   checkpoints save the new names; each count file of the new seed starts with the rows of seed 1
#   before the checkpoint's iteration T, and a count file of seed 1 that is missing makes the new
#   seed's file start at T; frames start at T;
# - the files of seed 1 stay as they are; the run report and later checkpoints are the new seed's.
#
# Volume and surface molecules in a closed 1 um box, 20 iterations of 1 us: 100 volume molecules
# A -> B, 1000 volume molecules C -> B, which don't diffuse, and 100 surface molecules S -> 0;
# counts of A, in ./react_data/seed_00001/A.dat as the checkpoint's observables.py names it, and of
# B, C and S with their default file names; ASCII frames every 2 iterations with the prefix
# ./viz_data/seed_00001/Scene.
# 'stopped' runs with seed 1, saves a checkpoint at T = 10 and stops at its checkpoint of
# iteration 15. Each case resumes a copy of it from the checkpoint of T in a child process, with
# build_model(), Model.load_checkpoint(), Config.seed = 2 and initialize(), and saves a checkpoint
# at iteration 18. initialize() makes again the stop at 15, which the checkpoint of T saved as a
# request not saved yet, into the new seed's checkpoints/seed_00002/it_15, so the resumed run
# stops there, and a second run_iterations() runs it to the end.

import sys
import os
import shutil
import subprocess
import filecmp

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TOTAL = 20
SAVED = 10    # T, the checkpoint that the cases resume
STOPPED = 15  # where 'stopped' stops
LATER = 18    # a checkpoint of the resumed runs
CHECKPOINT = os.path.join('checkpoints', 'seed_00001', 'it_' + str(SAVED))


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = TOTAL

    for n in 'AB':
        model.add_species(m.Species(name = n, diffusion_constant_3d = 1e-6))
    model.add_species(m.Species(name = 'C', diffusion_constant_3d = 0))
    model.add_species(m.Species(name = 'S', diffusion_constant_2d = 1e-7))
    sp = model.find_species
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_ab', reactants = [sp('A').inst()], products = [sp('B').inst()], fwd_rate = 1e5))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_cb', reactants = [sp('C').inst()], products = [sp('B').inst()], fwd_rate = 1e4))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_s', reactants = [sp('S').inst()], products = [], fwd_rate = 1e5))

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    for n, number in [('A', 100), ('C', 1000)]:
        model.add_release_site(m.ReleaseSite(
            name = 'rel_' + n, complex = sp(n).inst(), region = box, number_to_release = number))
    model.add_release_site(m.ReleaseSite(
        name = 'rel_S', complex = sp('S').inst(orientation = m.Orientation.UP), region = box,
        number_to_release = 100))
    model.add_count(m.Count(
        name = 'A', expression = m.CountTerm(species_pattern = sp('A').inst()),
        file_name = './react_data/seed_00001/A.dat'))
    for n in 'BCS':
        model.add_count(m.Count(name = n, expression = m.CountTerm(species_pattern = sp(n).inst())))
    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './viz_data/seed_00001/Scene', every_n_timesteps = 2))
    return model


def run_stopped():
    model = build_model()
    model.initialize()
    model.schedule_checkpoint(SAVED, True)
    model.schedule_checkpoint(STOPPED, False)
    model.run_iterations(TOTAL)
    model.end_simulation()


def run_resumed():
    model = build_model()
    model.load_checkpoint(CHECKPOINT)
    model.config.seed = 2
    model.initialize()
    print('FILE NAMES ' + model.counts[0].file_name + ' ' + model.viz_outputs[0].output_files_prefix)
    model.schedule_checkpoint(LATER, True)
    # the stop at STOPPED, made again by initialize()
    n = model.run_iterations(TOTAL - SAVED)
    assert n == STOPPED - SAVED, 'The first run_iterations simulated ' + str(n) + ' iterations'
    n = model.run_iterations(TOTAL - STOPPED)
    assert n == TOTAL - STOPPED, 'The second run_iterations simulated ' + str(n) + ' iterations'
    model.end_simulation()


def run_child(args, cwd):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + cwd + ':\n' + res.stdout + res.stderr
    return res.stdout


def read(path):
    with open(path, 'rb') as f:
        return f.read()


# the count file's bytes before row T, the rows of iterations 0 to T - 1
def rows_before_T(path):
    return b''.join(read(path).splitlines(keepends = True)[:SAVED])


def files_under(root, sub):
    res = set()
    for d, dirs, files in os.walk(os.path.join(root, sub)):
        dirs[:] = [x for x in dirs if x != '__pycache__']
        res.update(os.path.relpath(os.path.join(d, f), root) for f in files)
    return res


def frame(root, seed_dir, iteration):
    return read(os.path.join(root, 'viz_data', seed_dir, 'Scene.ascii.' + str(iteration) + '.dat'))


SEED_1_COUNTS = [os.path.join('react_data', 'seed_00001', n + '.dat') for n in 'ABCS']
SEED_2_COUNTS = [os.path.join('react_data', 'seed_00002', n + '.dat') for n in 'ABCS']
LINE = 'Checkpoint ' + CHECKPOINT + ', saved with seed 1, is resumed with seed 2: the random number ' \
       'generators start from seed 2, as in a run from the start.'


def check_resumed(d, out, b_missing = False):
    assert LINE + '\n' in out, 'The line about the seed is missing:\n' + out
    # the API objects got the new names
    assert 'FILE NAMES ./react_data/seed_00002/A.dat ./viz_data/seed_00002/Scene\n' in out, out

    # seed 1's outputs are as 'stopped' left them
    for sub in ['react_data/seed_00001', 'viz_data/seed_00001', 'checkpoints/seed_00001']:
        files = files_under('stopped', sub)
        if b_missing:
            files.discard(SEED_1_COUNTS[1])
        assert files == files_under(d, sub), sub
        assert all(filecmp.cmp(os.path.join('stopped', f), os.path.join(d, f), shallow = False) for f in files), sub
    assert filecmp.cmp(os.path.join('stopped', 'reports', 'run_report_00001.txt'),
                       os.path.join(d, 'reports', 'run_report_00001.txt'), shallow = False)

    # the new seed's count files start with seed 1's rows before T, and have a row for each
    # iteration to the end
    for f1, f2 in zip(SEED_1_COUNTS, SEED_2_COUNTS):
        rows = read(os.path.join(d, f2)).splitlines()
        if b_missing and f1 == SEED_1_COUNTS[1]:
            assert float(rows[0].split()[0]) == 1e-05 and len(rows) == TOTAL - SAVED + 1, rows
            continue
        assert read(os.path.join(d, f2)).startswith(rows_before_T(os.path.join('stopped', f1))), f2
        assert len(rows) == TOTAL + 1 and float(rows[-1].split()[0]) == 2e-05, rows

    # the reaction times drawn again: the counts of A, C and S are seed 1's at T, and differ from
    # seed 1's in the rows after T that 'stopped' has
    for f1, f2 in [(SEED_1_COUNTS[i], SEED_2_COUNTS[i]) for i in [0, 2, 3]]:
        rows_1 = read(os.path.join('stopped', f1)).splitlines()
        rows_2 = read(os.path.join(d, f2)).splitlines()
        assert len(rows_1) > SAVED + 2, rows_1
        assert rows_2[SAVED] == rows_1[SAVED], f2
        assert rows_2[SAVED + 1:len(rows_1)] != rows_1[SAVED + 1:], f2 + ' has the counts of seed 1 after T'
    # the molecules C, which wait for their reaction, got their new times at T: some reacted in the
    # iteration of T (about 9 of 905 expected), which hardly any could if they kept their saved
    # times as the times of their next step
    rows_c = read(os.path.join(d, SEED_2_COUNTS[2])).splitlines()
    assert float(rows_c[SAVED + 1].split()[1]) < float(rows_c[SAVED].split()[1]), rows_c

    # frames from T, the frame of T as seed 1's, later frames from other positions
    frames = sorted(os.listdir(os.path.join(d, 'viz_data', 'seed_00002')))
    assert frames == sorted('Scene.ascii.' + str(i) + '.dat' for i in range(SAVED, TOTAL + 1, 2)), frames
    assert frame(d, 'seed_00002', SAVED) == frame('stopped', 'seed_00001', SAVED)
    assert frame(d, 'seed_00002', SAVED + 2) != frame('stopped', 'seed_00001', SAVED + 2)

    # the run report and the later checkpoints are the new seed's, and the checkpoint names the
    # new seed's files
    assert os.path.isfile(os.path.join(d, 'reports', 'run_report_00002.txt'))
    assert sorted(os.listdir(os.path.join(d, 'checkpoints', 'seed_00002'))) == \
        ['it_' + str(STOPPED), 'it_' + str(LATER)], os.listdir(os.path.join(d, 'checkpoints', 'seed_00002'))
    later = os.path.join(d, 'checkpoints', 'seed_00002', 'it_' + str(LATER))
    with open(os.path.join(later, 'observables.py')) as f:
        observables = f.read()
    assert 'seed_00002' in observables and 'seed_00001' not in observables, observables


if __name__ == '__main__':
    if '--stopped' in sys.argv:
        run_stopped()
        sys.exit(0)
    if '--resumed' in sys.argv:
        run_resumed()
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    shutil.rmtree('stopped', ignore_errors = True)
    os.makedirs('stopped')
    run_child([this_file, '--stopped'], 'stopped')
    assert os.path.isfile(os.path.join('stopped', CHECKPOINT, 'simulation_state.bin'))
    # seed 1 has rows and frames after T, which the new seed does not copy
    assert len(read(os.path.join('stopped', SEED_1_COUNTS[0])).splitlines()) > SAVED

    cases_dir = os.path.abspath('cases')
    shutil.rmtree(cases_dir, ignore_errors = True)
    outs = {}
    for case in ['resumed', 'resumed_again', 'seed_1_B_missing']:
        d = os.path.join(cases_dir, case)
        shutil.copytree('stopped', d)
        if case == 'seed_1_B_missing':
            os.remove(os.path.join(d, SEED_1_COUNTS[1]))
        outs[case] = run_child([this_file, '--resumed'], d)
        check_resumed(d, outs[case], case == 'seed_1_B_missing')
        print('Case ' + case + ' passed.')

    # the same seed gives the same run
    a, b = os.path.join(cases_dir, 'resumed'), os.path.join(cases_dir, 'resumed_again')
    for sub in ['react_data/seed_00002', 'viz_data/seed_00002']:
        files = files_under(a, sub)
        assert files == files_under(b, sub) and \
            all(filecmp.cmp(os.path.join(a, f), os.path.join(b, f), shallow = False) for f in files), sub
    print('Passed: the resumes with seed 2 wrote the new seed\'s files, twice the same.')
