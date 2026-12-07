#!/usr/bin/env python3

# Checkpoints asked for the same iteration are saved together at its start: a folder asked for
# more than once is saved once, the simulation stops after all of them when any request asked it
# to stop, and none of these requests is written into these checkpoints' model.py as a request
# not saved yet. When requests for the same folder disagree on continue_simulation, a warning
# says so.
#
# Volume molecules A (1,000) -> B in a 1 um box, and one volume molecule Y released at the start
# of each iteration (so there are K + 1 during iteration K); counts every iteration; 40
# iterations; no callbacks.
#
# 'together' asks for these checkpoints:
# - before the run, from the main thread: iteration 20, stopping (continue_simulation has its
#   default, False), into checkpoints/seed_00001/it_20; and iteration 30, continuing;
# - in iteration 19, from a second thread: Model.schedule_checkpoint(continue_simulation = True,
#   custom_dir = 'first'), where iteration 0 asks for the iteration after the current one, 20;
#   Model.save_checkpoint(), which, during an iteration, saves at the start of the next one,
#   20, into checkpoints/seed_00001/it_20, and continues; and
#   Model.schedule_checkpoint(iteration = 20, continue_simulation = True).
# To make these requests in iteration 19, the model first runs 19 iterations. Then the second
# thread takes the GIL from the main thread at the start of the next Model.run_iterations call
# and keeps it while the simulation runs iteration 19 and waits for the GIL in its Ctrl-C check,
# the last event of each iteration of a Python model (without callbacks, the simulation takes
# the GIL only there), as in test 2721:
# - the main thread sets a short switch interval and, from C code with no Python bytecode in
#   between (call_from_c), opens the gate that the second thread waits at, adds up
#   GIL_HOLD_TERMS numbers, which keeps the GIL for a while, and calls Model.run_iterations;
# - the second thread, past the gate, waits for the GIL and, after one switch interval, asks the
#   main thread to drop it. The main thread runs C code and drops the GIL only in
#   Model.run_iterations; as the request is pending, CPython makes it wait there until the second
#   thread has taken the GIL (forced switching, Python/ceval_gil.c);
# - the second thread then, also from C code, adds up GIL_HOLD_TERMS numbers (meanwhile the
#   simulation runs iteration 19 and waits for the GIL; its own request to drop the GIL is looked
#   at only when this C code ends), reads the current iteration from the count of Y and makes
#   the three requests, none of which releases the GIL.
# So the requests are made in iteration 19 however fast the OS runs the second thread, also
# under full CPU load.
# At the start of iteration 20, it_20 and then 'first' must each be saved once, and the call
# must return after them; one warning names it_20. The next call continues to iteration 40 and
# saves it_30.
#
# 'reference' asks only for iteration 20, stopping, and iteration 30, continuing, before the run,
# and makes the same calls. Its it_20 must be byte-identical to both checkpoints of iteration 20
# of 'together', which hold the same state and list only the request for iteration 30.
# Each of it_20 and 'first' of 'together' is resumed through its own model.py, in the
# subfolders resumed_it_20 and resumed_first, which start with a copy of the count files of
# 'together'; the resume cuts them back to their sizes at iteration 20 (no run report there says
# that the run finished). The resumed runs must leave the count files of 'together' and save its
# it_30, byte for byte: its simulation_state.bin records the sizes of the count files.

import sys
import os
import shutil
import subprocess
import filecmp
import threading
import functools
import operator

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TIME_STEP = 1e-6
TOTAL = 40
SAVED = 20
LATER = 30
GIL_HOLD_TERMS = 10**7  # about 0.1 s of adding up; one iteration of this model takes far less
FIRST_DIR = 'first'
CHECKPOINTS = os.path.join('checkpoints', 'seed_00001')
WARNING = (
    'warning: Checkpoints into ' + os.path.join(CHECKPOINTS, 'it_' + str(SAVED)) + os.sep +
    ' were requested more than once for iteration ' + str(SAVED) +
    ', some to continue the simulation and some to stop it. The checkpoint is saved once, and ' +
    'the simulation stops after the checkpoints of iteration ' + str(SAVED) + ' are saved.')


def build_model():
    model = m.Model()
    model.config.time_step = TIME_STEP
    model.config.seed = 1
    model.config.total_iterations = TOTAL

    A = m.Species(name = 'A', diffusion_constant_3d = 1e-6)
    B = m.Species(name = 'B', diffusion_constant_3d = 1e-6)
    Y = m.Species(name = 'Y', diffusion_constant_3d = 1e-6)
    for s in [A, B, Y]:
        model.add_species(s)
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_ab', reactants = [A.inst()], products = [B.inst()], fwd_rate = 2e4))

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_A', complex = A.inst(), region = box, number_to_release = 1000))
    every_iteration = m.ReleasePattern(
        name = 'every_iteration', release_interval = TIME_STEP, train_duration = 1.0, train_interval = 2.0,
        number_of_trains = 1)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_Y', complex = Y.inst(), region = box, number_to_release = 1,
        release_pattern = every_iteration))

    counts = {}
    for s in [A, B, Y]:
        counts[s.name] = m.Count(
            name = s.name, expression = m.CountTerm(species_pattern = s.inst()),
            file_name = './react_data/seed_00001/' + s.name + '.dat', every_n_timesteps = 1)
        model.add_count(counts[s.name])
    return model, counts['Y']


def check_returned(what, n, expected):
    assert n == expected, what + ' simulated ' + str(n) + ' iterations instead of ' + str(expected)


def call_from_c(*functions):
    # calls the functions one after another from C code, with no Python bytecode in between, so
    # that the calling thread keeps the GIL from the first to the last; returns their results
    return list(map(operator.methodcaller('__call__'), functions))


def run_together():
    model, count_y = build_model()
    model.initialize()
    model.schedule_checkpoint(iteration = SAVED)
    model.schedule_checkpoint(iteration = LATER, continue_simulation = True)

    check_returned('The first run_iterations', model.run_iterations(SAVED - 1), SAVED - 1)

    # a thread that waits this long for the GIL asks the thread that holds it to drop it
    sys.setswitchinterval(0.001)
    gate = threading.Lock()
    gate.acquire()
    result = {}
    def body():
        try:
            gate.acquire()
            # this thread now holds the GIL, which the main thread handed over in run_iterations
            values = call_from_c(
                functools.partial(sum, range(GIL_HOLD_TERMS)), count_y.get_current_value,
                functools.partial(model.schedule_checkpoint, continue_simulation = True, custom_dir = FIRST_DIR),
                model.save_checkpoint,
                functools.partial(model.schedule_checkpoint, iteration = SAVED, continue_simulation = True))
            # the simulation waited for the GIL in the Ctrl-C check of iteration SAVED - 1
            result['iteration'] = int(round(values[1])) - 1
        except Exception as e:
            result['error'] = repr(e)
    thread = threading.Thread(target = body)
    thread.start()
    n = call_from_c(
        gate.release, functools.partial(sum, range(GIL_HOLD_TERMS)),
        functools.partial(model.run_iterations, TOTAL - (SAVED - 1)))[2]
    thread.join()
    assert 'error' not in result, 'The second thread failed: ' + result['error']
    assert result['iteration'] == SAVED - 1, \
        'The requests were made in iteration ' + str(result['iteration']) + ' instead of ' + str(SAVED - 1)
    # iteration SAVED - 1, then the checkpoints of iteration SAVED stop the simulation
    check_returned('The second run_iterations', n, 1)
    check_returned('The third run_iterations', model.run_iterations(TOTAL - SAVED), TOTAL - SAVED)
    model.end_simulation()


def run_reference():
    model, count_y = build_model()
    model.initialize()
    model.schedule_checkpoint(iteration = SAVED)
    model.schedule_checkpoint(iteration = LATER, continue_simulation = True)
    check_returned('The first run_iterations', model.run_iterations(TOTAL), SAVED)
    check_returned('The second run_iterations', model.run_iterations(TOTAL - SAVED), TOTAL - SAVED)
    model.end_simulation()


def run_child(args, cwd):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + cwd + ':\n' + res.stdout + res.stderr
    return res


def fresh_dir(d):
    shutil.rmtree(d, ignore_errors = True)
    os.makedirs(d)


def same_folders(a, b):
    files_a = sorted(os.listdir(a))
    files_b = sorted(os.listdir(b))
    if files_a != files_b:
        return False
    return all(filecmp.cmp(os.path.join(a, f), os.path.join(b, f), shallow = False) for f in files_a)


def count_rows(d):
    rows = {}
    counts_dir = os.path.join(d, 'react_data', 'seed_00001')
    for f in sorted(os.listdir(counts_dir)):
        with open(os.path.join(counts_dir, f)) as fin:
            rows[f] = fin.read().splitlines()
    return rows


if __name__ == '__main__':
    if '--together' in sys.argv:
        run_together()
        sys.exit(0)
    if '--reference' in sys.argv:
        run_reference()
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    saved_dir = os.path.join(CHECKPOINTS, 'it_' + str(SAVED))
    later_dir = os.path.join(CHECKPOINTS, 'it_' + str(LATER))

    # in the test's folder
    for d in ['checkpoints', FIRST_DIR, 'react_data']:
        shutil.rmtree(d, ignore_errors = True)
    res = run_child([this_file, '--together'], '.')
    output = res.stdout + res.stderr

    saving = [line for line in res.stdout.splitlines() if line.startswith('Saving scheduled checkpoint')]
    expected_saving = [
        'Saving scheduled checkpoint in iteration ' + str(SAVED) + ' into ' + saved_dir + os.sep,
        'Saving scheduled checkpoint in iteration ' + str(SAVED) + ' into ' + FIRST_DIR,
        'Saving scheduled checkpoint in iteration ' + str(LATER) + ' into ' + later_dir + os.sep]
    assert saving == expected_saving, 'The checkpoints were saved as\n' + '\n'.join(saving) + \
        '\ninstead of\n' + '\n'.join(expected_saving) + '\n' + output
    warnings = [line for line in res.stderr.splitlines() if 'warning' in line.lower()]
    assert warnings == [WARNING], 'The warnings were\n' + '\n'.join(warnings) + '\ninstead of\n' + WARNING

    with open(os.path.join(saved_dir, 'model.py')) as f:
        requests = [line for line in f.read().splitlines() if 'schedule_checkpoint(' in line]
    assert len(requests) == 1, saved_dir + '/model.py asks for ' + str(len(requests)) + \
        ' checkpoints instead of one, for iteration ' + str(LATER)
    assert same_folders(saved_dir, FIRST_DIR), \
        saved_dir + ' and ' + FIRST_DIR + ' differ, though they hold the same state and requests'

    # the same checkpoints of iteration SAVED with a single request
    fresh_dir('reference')
    run_child([this_file, '--reference'], 'reference')
    assert same_folders(saved_dir, os.path.join('reference', saved_dir)), \
        saved_dir + ' differs from the one saved by a single request'

    rows_u = count_rows('.')
    for name in sorted(rows_u):
        assert len(rows_u[name]) == TOTAL + 1, name + ' has ' + str(len(rows_u[name])) + ' rows'

    # resumes through each checkpoint's own model.py
    for checkpoint_dir, resumed_dir in [(saved_dir, 'resumed_it_' + str(SAVED)), (FIRST_DIR, 'resumed_first')]:
        fresh_dir(resumed_dir)
        shutil.copytree('react_data', os.path.join(resumed_dir, 'react_data'))
        run_child([os.path.abspath(os.path.join(checkpoint_dir, 'model.py'))], resumed_dir)
        rows_r = count_rows(resumed_dir)
        assert sorted(rows_r) == sorted(rows_u), resumed_dir + ' wrote the count files ' + str(sorted(rows_r))
        for name in sorted(rows_u):
            assert rows_r[name] == rows_u[name], \
                resumed_dir + ': ' + name + ' differs from the uninterrupted run\'s'
        resumed_saved = sorted(os.listdir(os.path.join(resumed_dir, CHECKPOINTS)))
        assert resumed_saved == ['it_' + str(LATER)], resumed_dir + ' saved ' + str(resumed_saved)
        assert same_folders(later_dir, os.path.join(resumed_dir, later_dir)), \
            resumed_dir + ': ' + later_dir + ' differs from the uninterrupted run\'s'

    print('Passed: the checkpoints of iteration ' + str(SAVED) + ' were saved together, each folder once, ' +
          'and the runs resumed from them equal the uninterrupted run.')
