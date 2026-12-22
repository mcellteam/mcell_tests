#!/usr/bin/env python3

# Ctrl-C during Model.run_iterations ends the call where the running iteration ends, as if it had
# been asked for fewer iterations, and raises KeyboardInterrupt. A script that catches it can go
# on, end the simulation or save a checkpoint (decision 3A of 2026-12-21). Before, the next flush
# of the count files emptied them, a second Ctrl-C wasn't noticed, and a checkpoint saved next
# repeated the iteration when it was resumed.
#
# 1 us iterations, seed 1, a closed 1 um box, volume and surface molecules:
# - volume: 1,000 A -> B at 2e4 /s;
# - surface: 200 S -> Q at 1e4 /s, on the box; they diffuse.
# 'short_steps': 20 iterations. One volume molecule Y is released at the start of every
# iteration; counts and ASCII frames in every iteration.
# 'long_steps': 40 iterations. A and S have a custom time step of 5 us; counts and frames every 20
# iterations, so that no barrier cuts their steps between the calls and those.
#
# Each run is in a child process and a folder of its own. Its calls of run_iterations are listed
# in RUNS; a call marked CTRL_C gets Ctrl-C (SIGINT) in its first iteration, see run_with_ctrl_c.
# With 'short_steps':
# - 'uninterrupted': run_iterations(10) twice;
# - the test's folder: the second call gets Ctrl-C in iteration 10, the next one, of the 9
#   iterations left, gets it in iteration 11, and run_iterations(8) runs the rest: the count files
#   and frames of 'uninterrupted', byte for byte;
# - 'ended': Ctrl-C in iteration 10, then end_simulation(): the count files and frames of 'short',
#   whose second call is run_iterations(1), up to those of iteration 11;
# - 'saved': Ctrl-C in iteration 10, then save_checkpoint(), which saves it_11; 'resumed', a copy
#   of its outputs, is resumed from it_11 and must write the files of 'uninterrupted';
# - 'at_call_end': with config.checkpoint_at_run_iterations_end, Ctrl-C in iteration 10, then two
#   schedule_checkpoint(0), with an export between them that takes up the first: both checkpoints
#   are saved at 11, where the interrupted call ended, and the files are those of 'uninterrupted'.
# With 'long_steps', where A and S are past the end of the iteration that gets Ctrl-C:
# - 'uninterrupted_long': run_iterations(10) and run_iterations(30);
# - 'interrupted_long': Ctrl-C in iterations 10 and 11, in calls that would end at 18 and 17, then
#   run_iterations(28): the files of 'uninterrupted_long'. So the ends that the calls didn't reach
#   aren't barriers any more: 'split_long', whose calls end at 10, 18 and 40, writes other files.
# The tester compares the test folder's count files and last frame with ref_react_data_4 and
# ref_viz_data_4, written by 'uninterrupted'.

import sys
import os
import json
import shutil
import signal
import subprocess
import threading
import functools
import operator
import filecmp

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TOTAL = 20
TOTAL_LONG = 40
SEED_DIR = 'seed_00001'
CHECKPOINTS = os.path.join('checkpoints', SEED_DIR)
OUTCOMES = 'outcomes.json'
GIL_HOLD_TERMS = 10**7  # about 0.1 s of adding up

CTRL_C = 'Ctrl-C'
# the calls of run_iterations of each run, and the iterations in which they get Ctrl-C
RUNS = {
    'uninterrupted': ([10, 10], []),
    '.': ([10, (10, CTRL_C), (9, CTRL_C), 8], [10, 11]),
    'short': ([10, 1], []),
    'ended': ([10, (10, CTRL_C)], [10]),
    'saved': ([10, (10, CTRL_C)], [10]),
    'resumed': ([9], []),
    'at_call_end': ([10, (10, CTRL_C), 9], [10]),
    'uninterrupted_long': ([10, 30], []),
    'interrupted_long': ([10, (8, CTRL_C), (6, CTRL_C), 28], [10, 11]),
    'split_long': ([10, 8, 22], []),
}


def build_model(long_steps):
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = TOTAL_LONG if long_steps else TOTAL

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    custom = {'custom_time_step': 5e-6} if long_steps else {}
    sp = {
        'A': m.Species(name = 'A', diffusion_constant_3d = 1e-6, **custom),
        'B': m.Species(name = 'B', diffusion_constant_3d = 1e-6),
        'S': m.Species(name = 'S', diffusion_constant_2d = 1e-7, **custom),
        'Q': m.Species(name = 'Q', diffusion_constant_2d = 1e-7),
    }
    if not long_steps:
        sp['Y'] = m.Species(name = 'Y', diffusion_constant_3d = 1e-6)
    for s in sp.values():
        model.add_species(s)

    up = m.Orientation.UP
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_ab', reactants = [sp['A'].inst()], products = [sp['B'].inst()], fwd_rate = 2e4))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_sq', reactants = [sp['S'].inst(orientation = up)], products = [sp['Q'].inst(orientation = up)],
        fwd_rate = 1e4))

    model.add_release_site(m.ReleaseSite(
        name = 'rel_A', complex = sp['A'].inst(), region = box, number_to_release = 1000))
    model.add_release_site(m.ReleaseSite(
        name = 'rel_S', complex = sp['S'].inst(orientation = up), region = box, number_to_release = 200))
    if not long_steps:
        every_iteration = m.ReleasePattern(
            name = 'every_iteration', release_interval = 1e-6, train_duration = 1.0, train_interval = 2.0,
            number_of_trains = 1)
        model.add_release_site(m.ReleaseSite(
            name = 'rel_Y', complex = sp['Y'].inst(), region = box, number_to_release = 1,
            release_pattern = every_iteration))

    period = 20 if long_steps else 1
    for n in sp:
        model.add_count(m.Count(
            name = n, expression = m.CountTerm(species_pattern = sp[n].inst()),
            file_name = './react_data/' + SEED_DIR + '/' + n + '.dat', every_n_timesteps = period))
    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './viz_data/' + SEED_DIR + '/Scene',
        every_n_timesteps = period))
    return model


def call_from_c(*functions):
    # calls the functions one after another from C code, with no Python bytecode in between, so
    # that the calling thread doesn't drop the GIL between them; returns their results
    return list(map(operator.methodcaller('__call__'), functions))


def run_with_ctrl_c(model, n):
    # model.run_iterations(n) that gets SIGINT in its first iteration, however fast the OS runs the
    # threads. The simulation takes the GIL only for the Ctrl-C check at the end of each iteration.
    # As in test 2721, a second thread waits for the GIL and asks the main thread to drop it; the
    # main thread runs C code and drops the GIL only in run_iterations, and CPython makes it wait
    # there until the second thread has taken it. The second thread sends SIGINT, whose handler runs
    # before pthread_kill returns, before it drops the GIL, so the first Ctrl-C check finds it.
    sys.setswitchinterval(0.001)
    gate = threading.Lock()
    gate.acquire()

    def body():
        send = functools.partial(signal.pthread_kill, threading.get_ident(), signal.SIGINT)
        call_from_c(gate.acquire, send)

    thread = threading.Thread(target = body)
    thread.start()
    try:
        call_from_c(
            gate.release, functools.partial(sum, range(GIL_HOLD_TERMS)), functools.partial(model.run_iterations, n))
        return 'returned'
    except KeyboardInterrupt:
        return 'KeyboardInterrupt'
    finally:
        thread.join()


def run_mode(mode):
    model = build_model(mode.endswith('_long'))
    if mode == 'at_call_end':
        model.config.checkpoint_at_run_iterations_end = True
    if mode == 'resumed':
        model.load_checkpoint(os.path.join(CHECKPOINTS, 'it_11'))
    model.initialize()

    outcomes = []
    for call in RUNS[mode][0]:
        if isinstance(call, tuple):
            outcomes.append(run_with_ctrl_c(model, call[0]))
            if mode == 'at_call_end':
                model.schedule_checkpoint(0, True, 'before_export')
                model.export_viz_data_model('viz_data_model.json')
                model.schedule_checkpoint(0, True, 'after_export')
        else:
            outcomes.append(model.run_iterations(call))
    if mode == 'saved':
        model.save_checkpoint()
    else:
        model.end_simulation()
    with open(OUTCOMES, 'w') as f:
        json.dump(outcomes, f)


def run_child(mode):
    os.makedirs(mode, exist_ok = True)
    res = subprocess.run([sys.executable, os.path.abspath(__file__), '--mode', mode],
                         cwd = mode, capture_output = True, text = True)
    assert res.returncode == 0, mode + ' failed:\n' + res.stdout + res.stderr
    warnings = [l for l in res.stderr.splitlines() if l.startswith('warning: ')]
    assert warnings == [], mode + ' warned ' + str(warnings)

    calls, interrupted = RUNS[mode]
    with open(os.path.join(mode, OUTCOMES)) as f:
        outcomes = json.load(f)
    expected = ['KeyboardInterrupt' if isinstance(c, tuple) else c for c in calls]
    assert outcomes == expected, mode + ': the calls gave ' + str(outcomes) + ' instead of ' + str(expected)
    caught = [l for l in res.stdout.splitlines() if l.startswith('Caught Ctrl-C')]
    assert caught == ['Caught Ctrl-C signal in iteration ' + str(i) + '.' for i in interrupted], \
        mode + ' printed ' + str(caught)
    return res.stdout


def output_files(root):
    res = []
    for sub in ['react_data', 'viz_data']:
        for d, _, files in os.walk(os.path.join(root, sub)):
            res.extend(os.path.relpath(os.path.join(d, f), root) for f in files)
    return sorted(res)


def differing_files(dir1, dir2):
    files = output_files(dir1)
    assert files and files == output_files(dir2), dir1 + ' and ' + dir2 + ' hold different files:\n' + \
        str(files) + '\n' + str(output_files(dir2))
    return [f for f in files if not filecmp.cmp(os.path.join(dir1, f), os.path.join(dir2, f), shallow = False)]


def check_same_files(dir1, dir2):
    differ = differing_files(dir1, dir2)
    assert differ == [], 'Files of ' + dir2 + ' that differ from those of ' + dir1 + ':\n' + '\n'.join(differ)


if __name__ == '__main__':
    if '--mode' in sys.argv:
        run_mode(sys.argv[sys.argv.index('--mode') + 1])
        sys.exit(0)

    for d in [r for r in RUNS if r != '.'] + ['react_data', 'viz_data', 'checkpoints']:
        if os.path.isdir(d):
            shutil.rmtree(d)

    # going on
    run_child('uninterrupted')
    out = run_child('.')
    assert 'Iteration 20, simulation finished successfully\n' in out, out
    check_same_files('uninterrupted', '.')

    # ending the simulation
    for mode in ['short', 'ended']:
        out = run_child(mode)
        assert 'Iteration 11, simulation finished successfully\n' in out, mode + ':\n' + out
    check_same_files('short', 'ended')

    # saving a checkpoint, and resuming from it
    out = run_child('saved')
    assert os.listdir(os.path.join('saved', CHECKPOINTS)) == ['it_11'], out
    for sub in ['react_data', 'viz_data', 'checkpoints']:
        shutil.copytree(os.path.join('saved', sub), os.path.join('resumed', sub))
    run_child('resumed')
    check_same_files('uninterrupted', 'resumed')

    # checkpoints whose iteration MCell chooses, with the switch
    out = run_child('at_call_end')
    saved = [l for l in out.splitlines() if l.startswith('Saved checkpoint')]
    assert len(saved) == 2 and all(l.startswith('Saved checkpoint in iteration 11 into ') for l in saved), str(saved)
    check_same_files('uninterrupted', 'at_call_end')

    # molecules past the end of the interrupted iteration
    for mode in ['uninterrupted_long', 'interrupted_long', 'split_long']:
        run_child(mode)
    check_same_files('uninterrupted_long', 'interrupted_long')
    assert differing_files('uninterrupted_long', 'split_long') != [], 'a call that ends at 18 changes nothing'

    print('Passed')
