#!/usr/bin/env python3

# Model.run_iterations refuses a call that would end after config.total_iterations, and a
# negative number of iterations or one that is not a number; config.total_iterations is
# refused after initialize() (decisions 2A and 3A of 2026-12-18). A refused call changes
# nothing, and a resumed model may set a larger total before initialize().
#
# Volume molecules only: 200 A -> B at 1e4 /s in a closed 1 um box, 30 iterations of 1 us,
# seed 1, counts of A and B in every iteration, ASCII frames every 5 iterations.
#
# Runs, each in a child process and a folder of its own, that record the outcome of each call:
# - 'plain': run_iterations(30);
# - the test's folder: schedule_checkpoint(35), then run_iterations(40), refused; 30, which
#   runs; 1, refused; and 0, which runs none. The checkpoint of 35 is never saved, without a
#   warning;
# - 'values': -1, -0.5 and nan are refused with ValueError; inf, 1e30 and 1234567 with
#   RuntimeError; 2.7 runs 2 iterations, 0.9 none, and 28 the rest;
# - 'set_after': config.total_iterations = 120 after initialize() is refused and the total
#   stays 30: run_iterations(30) runs, 1 is refused.
# The test's folder, 'values' and 'set_after' must write the count files and frames of
# 'plain', byte for byte.
# - 'stopped': a checkpoint at 20 stops the run;
# - 'lower': a copy of the outputs of 'stopped', resumed from it_20 by build_model(),
#   Model.load_checkpoint(), config.total_iterations = 10 and initialize(): the call that a
#   checkpoint's model.py makes, run_iterations(total_iterations - initial_iteration), here
#   -10, is refused with ValueError, and run_iterations(0) with RuntimeError, since the run is
#   already past its total;
# - 'raised': the same with config.total_iterations = 120 and a checkpoint at 95:
#   run_iterations(100) runs to 120, and the resumed run names its frames and checkpoint folders
#   with three digits (Scene.ascii.020.dat, it_095), next to the two digits of the first run
#   (Scene.ascii.15.dat, it_20);
# - 'long': an uninterrupted run with config.total_iterations = 120 and the checkpoints of 20
#   and 95. 'raised' must write its count files and frames, byte for byte; only the names of the
#   frames of the first run differ.
# The tester compares the test folder's count files and last frame with ref_react_data_4 and
# ref_viz_data_4, written by 'plain'.

import sys
import os
import json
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

TOTAL = 30
STOP = 20  # the checkpoint of 'stopped', where 'lower' and 'raised' resume
RAISED_TOTAL = 120
LOWER_TOTAL = 10
RAISED_CHECKPOINT = 95
REQUEST_PAST_TOTAL = 35
SEED_DIR = 'seed_00001'
CHECKPOINTS = os.path.join('checkpoints', SEED_DIR)
VIZ = os.path.join('viz_data', SEED_DIR)
CALLS = 'calls.json'

NOT_NEGATIVE = 'Model.run_iterations: the number of iterations must be 0 or more, not '
SET_AFTER = "Value 'total_iterations' of Config cannot be set after model is initialized."


def past_total(arg, end, total):
    return 'Model.run_iterations(' + arg + ') would end at iteration ' + end + \
        ', after config.total_iterations, ' + str(total) + \
        '. To run more iterations, set a larger config.total_iterations before Model.initialize().'


# the argument and outcome of each call of each run
EXPECTED = {
    'plain': [
        ['30', 'returned', 30],
    ],
    'past': [
        ['40', 'RuntimeError', past_total('40', '40', TOTAL)],
        ['30', 'returned', 30],
        ['1', 'RuntimeError', past_total('1', '31', TOTAL)],
        ['0', 'returned', 0],
    ],
    'values': [
        ['-1', 'ValueError', NOT_NEGATIVE + '-1.'],
        ['-0.5', 'ValueError', NOT_NEGATIVE + '-0.5.'],
        ['nan', 'ValueError', NOT_NEGATIVE + 'nan.'],
        ['inf', 'RuntimeError', past_total('inf', 'inf', TOTAL)],
        ['1e+30', 'RuntimeError', past_total('1e+30', '1e+30', TOTAL)],
        ['2.7', 'returned', 2],
        ['0.9', 'returned', 0],
        ['1234567', 'RuntimeError', past_total('1234567', '1234569', TOTAL)],
        ['28', 'returned', 28],
    ],
    'set_after': [
        ['total_iterations = 120', 'RuntimeError', SET_AFTER],
        ['total_iterations', 'is', 30.0],
        ['30', 'returned', 30],
        ['1', 'RuntimeError', past_total('1', '31', TOTAL)],
    ],
    'stopped': [
        ['30', 'returned', STOP],
    ],
    'lower': [
        ['-10.0', 'ValueError', NOT_NEGATIVE + '-10.'],
        ['0', 'RuntimeError', past_total('0', str(STOP), LOWER_TOTAL)],
    ],
    'raised': [
        ['100', 'returned', 100],
    ],
    'long': [
        ['120', 'returned', 120],
    ],
}


def build_model(total):
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = total

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    a = m.Species(name = 'A', diffusion_constant_3d = 1e-6)
    b = m.Species(name = 'B', diffusion_constant_3d = 1e-6)
    model.add_species(a)
    model.add_species(b)
    model.add_reaction_rule(m.ReactionRule(name = 'rxn_ab', reactants = [a.inst()], products = [b.inst()],
                                           fwd_rate = 1e4))
    model.add_release_site(m.ReleaseSite(name = 'rel_a', complex = a.inst(), region = box, number_to_release = 200))
    for s in [a, b]:
        model.add_count(m.Count(
            name = s.name, expression = m.CountTerm(species_pattern = s.inst()),
            file_name = './react_data/' + SEED_DIR + '/' + s.name + '.dat', every_n_timesteps = 1))
    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './' + VIZ + '/Scene', every_n_timesteps = 5))
    return model


class Calls:
    def __init__(self, model):
        self.model = model
        self.outcomes = []

    def run(self, n):
        try:
            self.outcomes.append([repr(n), 'returned', self.model.run_iterations(n)])
        except (ValueError, RuntimeError) as e:
            self.outcomes.append([repr(n), type(e).__name__, str(e)])

    def set_total(self, total):
        try:
            self.model.config.total_iterations = total
            self.outcomes.append(['total_iterations = ' + repr(total), 'accepted'])
        except RuntimeError as e:
            self.outcomes.append(['total_iterations = ' + repr(total), type(e).__name__, str(e)])
        self.outcomes.append(['total_iterations', 'is', self.model.config.total_iterations])

    def save(self):
        with open(CALLS, 'w') as f:
            json.dump(self.outcomes, f)


def run_mode(mode):
    if mode in ['lower', 'raised']:
        model = build_model(TOTAL)
        model.load_checkpoint(os.path.join(CHECKPOINTS, 'it_' + str(STOP)))
        model.config.total_iterations = LOWER_TOTAL if mode == 'lower' else RAISED_TOTAL
    else:
        model = build_model(RAISED_TOTAL if mode == 'long' else TOTAL)
    model.initialize()
    calls = Calls(model)
    if mode == 'plain':
        calls.run(30)
    elif mode == 'past':
        model.schedule_checkpoint(REQUEST_PAST_TOTAL, True)
        for n in [40, 30, 1, 0]:
            calls.run(n)
    elif mode == 'values':
        for n in [-1, -0.5, float('nan'), float('inf'), 1e30, 2.7, 0.9, 1234567, 28]:
            calls.run(n)
    elif mode == 'set_after':
        calls.set_total(120)
        for n in [30, 1]:
            calls.run(n)
    elif mode == 'stopped':
        model.schedule_checkpoint(STOP, False)
        calls.run(30)
    elif mode == 'lower':
        # what a checkpoint's model.py calls when customization.py has no custom_resume_and_run
        calls.run(model.config.total_iterations - model.config.initial_iteration)
        calls.run(0)
    elif mode == 'raised':
        model.schedule_checkpoint(RAISED_CHECKPOINT, True)
        calls.run(100)
    elif mode == 'long':
        model.schedule_checkpoint(STOP, True)
        model.schedule_checkpoint(RAISED_CHECKPOINT, True)
        calls.run(120)
    calls.save()
    model.end_simulation()


def run_child(mode, cwd):
    res = subprocess.run([sys.executable, os.path.abspath(__file__), '--mode', mode],
                         cwd = cwd, capture_output = True, text = True)
    assert res.returncode == 0, mode + ' failed in ' + cwd + ':\n' + res.stdout + res.stderr
    with open(os.path.join(cwd, CALLS)) as f:
        outcomes = json.load(f)
    assert outcomes == EXPECTED[mode], mode + ' recorded ' + str(outcomes)
    return res


def warnings_of(res):
    return [l for l in res.stderr.splitlines() if l.startswith('warning: ')]


def files_of(root, sub):
    d = os.path.join(root, sub)
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def same_files(dir1, dir2, sub, names1, names2 = None):
    if names2 is None:
        names2 = names1
    differ = [n1 + ' ' + n2 for n1, n2 in zip(names1, names2)
              if not filecmp.cmp(os.path.join(dir1, sub, n1), os.path.join(dir2, sub, n2), shallow = False)]
    assert differ == [], 'Files of ' + os.path.join(dir1, sub) + ' and ' + os.path.join(dir2, sub) + \
        ' that differ:\n' + '\n'.join(differ)
    return len(names1)


def same_outputs(dir1, dir2):
    n = 0
    for sub in [os.path.join('react_data', SEED_DIR), VIZ]:
        names = files_of(dir1, sub)
        assert names and names == files_of(dir2, sub), \
            os.path.join(dir1, sub) + ' and ' + os.path.join(dir2, sub) + ' hold different files'
        n += same_files(dir1, dir2, sub, names)
    return n


def frame(it, digits):
    return 'Scene.ascii.' + str(it).zfill(digits) + '.dat'


if __name__ == '__main__':
    if '--mode' in sys.argv:
        run_mode(sys.argv[sys.argv.index('--mode') + 1])
        sys.exit(0)

    for d in ['plain', 'values', 'set_after', 'stopped', 'lower', 'raised', 'long',
              'react_data', 'viz_data', 'checkpoints', CALLS]:
        if os.path.isdir(d):
            shutil.rmtree(d)
        elif os.path.exists(d):
            os.remove(d)

    # refused calls change nothing
    for mode in ['plain', 'values', 'set_after']:
        os.makedirs(mode)
        res = run_child(mode, mode)
        assert warnings_of(res) == [], mode + ' warned ' + str(warnings_of(res))
        assert 'Iteration 30, simulation finished successfully\n' in res.stdout, mode + ':\n' + res.stdout
    res = run_child('past', '.')
    assert warnings_of(res) == [], 'the test folder warned ' + str(warnings_of(res))
    assert 'Iteration 30, simulation finished successfully\n' in res.stdout, res.stdout
    assert not os.path.exists('checkpoints'), 'the checkpoint of 35 was saved'
    n = same_outputs('plain', '.')
    for mode in ['values', 'set_after']:
        same_outputs('plain', mode)

    # resumes with another total
    os.makedirs('stopped')
    res = run_child('stopped', 'stopped')
    assert 'Iteration 20, simulation finished successfully, terminated with a checkpoint' in res.stdout, res.stdout
    for mode in ['lower', 'raised']:
        for sub in ['react_data', 'viz_data', 'checkpoints']:
            shutil.copytree(os.path.join('stopped', sub), os.path.join(mode, sub))
        res = run_child(mode, mode)
        assert warnings_of(res) == [], mode + ' warned ' + str(warnings_of(res))
    assert 'Iteration 120, simulation finished successfully\n' in res.stdout, res.stdout

    os.makedirs('long')
    res = run_child('long', 'long')
    assert warnings_of(res) == [], 'long warned ' + str(warnings_of(res))
    first_run = list(range(0, STOP, 5))
    resumed = list(range(STOP, RAISED_TOTAL + 1, 5))
    raised_frames = sorted([frame(i, 2) for i in first_run] + [frame(i, 3) for i in resumed])
    assert files_of('raised', VIZ) == raised_frames, 'raised wrote frames ' + str(files_of('raised', VIZ))
    assert files_of('raised', CHECKPOINTS) == ['it_095', 'it_20'], \
        'raised has checkpoints ' + str(files_of('raised', CHECKPOINTS))
    assert files_of('long', CHECKPOINTS) == ['it_020', 'it_095'], \
        'long has checkpoints ' + str(files_of('long', CHECKPOINTS))
    counts = files_of('long', os.path.join('react_data', SEED_DIR))
    assert counts == files_of('raised', os.path.join('react_data', SEED_DIR))
    n_resumed = same_files('long', 'raised', os.path.join('react_data', SEED_DIR), counts)
    n_resumed += same_files('long', 'raised', VIZ, [frame(i, 3) for i in first_run + resumed],
                            [frame(i, 2) for i in first_run] + [frame(i, 3) for i in resumed])
    print('The refused calls changed none of the ' + str(n) + ' count files and frames, and the resume with ' +
          'a larger total wrote the ' + str(n_resumed) + ' count files and frames of the uninterrupted run.')
