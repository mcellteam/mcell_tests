#!/usr/bin/env python3

# Model.schedule_checkpoint(iteration=N) called while iteration N runs saves the checkpoint at the
# start of iteration N + 1, under that iteration's number, with a warning (test 2790 checks it).
# A resume from such a checkpoint continues exactly like the uninterrupted run.
#
# The model of test 2710 for 50 iterations: volume molecules A (1,000), B, X and C in a closed
# 1 um box 'box' with a transparent 0.4 um box 'inner' inside: A -> B + X, X -> 0, B + B -> C.
# Surface molecules S (300, on 'box'): S -> T, and B + S -> S. Shuffles every 5 iterations.
# A reaction callback on rxn_abx acts at the first reaction of:
# - iteration 20: it calls model.schedule_checkpoint(iteration=20, continue_simulation=True);
# - iteration 30: a threading.Timer thread calls
#   model.schedule_checkpoint(iteration=30, continue_simulation=True), and the callback waits
#   until that call has returned, so that the call is made during iteration 30.
# Neither call saves anything before it returns. The checkpoints are saved at the start of
# iterations 21 and 31. Both hold the request for iteration 40, made before the run, which
# Model.initialize() of a run resumed from them makes again.
#
# The model runs three times, each in a child process:
# - 'uninterrupted', in the test's folder;
# - 'resumed' from checkpoint it_21, in the subfolder resumed_21: the uninterrupted run's
#   checkpoint is loaded into the model this file builds, as the checkpoint's model.py does;
# - 'resumed' from checkpoint it_31 in the same way, in the subfolder resumed_31.
# Each run registers the callback: a checkpoint's model.py can't, and simulation_state.bin
# records how many callbacks were registered. The run resumed from it_21 saves it_31 as the
# uninterrupted run did.
# Each resumed run starts with a copy of the uninterrupted run's count files, which the resume
# cuts back to their sizes at the checkpoint (no run report there says that the run finished).
# It must leave the uninterrupted run's count files, write its visualization files from its first
# iteration on, and save its checkpoints after that iteration, byte for byte: their
# simulation_state.bin records the sizes of the count files. The tester also compares the
# uninterrupted run's count files and last frame with ref_react_data_4 and ref_viz_data_4.

import sys
import os
import math
import shutil
import subprocess
import filecmp
import threading

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TIME_STEP = 1e-6
TOTAL = 50
FROM_CALLBACK = 20  # the callback asks for this iteration while it runs
FROM_THREAD = 30    # a thread asks for this iteration while it runs
LATER = 40          # a checkpoint asked for before the run
CHECKPOINTS = os.path.join('checkpoints', 'seed_00001')


def build_model():
    model = m.Model()
    model.config.time_step = TIME_STEP
    model.config.seed = 1
    model.config.total_iterations = TOTAL
    model.config.molecules_order_random_shuffle_periodicity = 5

    sp = {n: m.Species(name = n, diffusion_constant_3d = 1e-6) for n in 'ABXC'}
    sp['S'] = m.Species(name = 'S', diffusion_constant_2d = 1e-7)
    sp['T'] = m.Species(name = 'T', diffusion_constant_2d = 1e-7)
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
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_st', reactants = [sp['S'].inst()], products = [sp['T'].inst()], fwd_rate = 1e3))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_bs',
        reactants = [sp['B'].inst(orientation = m.Orientation.UP), sp['S'].inst(orientation = m.Orientation.UP)],
        products = [sp['S'].inst(orientation = m.Orientation.UP)], fwd_rate = 1e9))

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    transp = m.SurfaceClass(
        name = 'transp', type = m.SurfacePropertyType.TRANSPARENT, affected_complex_pattern = m.AllMolecules)
    model.add_surface_class(transp)
    inner = m.geometry_utils.create_box('inner', 0.4)
    inner.surface_class = transp
    model.add_geometry_object(inner)

    model.add_release_site(m.ReleaseSite(
        name = 'rel_A', complex = sp['A'].inst(), region = box - inner, number_to_release = 1000))
    model.add_release_site(m.ReleaseSite(
        name = 'rel_S', complex = sp['S'].inst(orientation = m.Orientation.UP), region = box,
        number_to_release = 300))

    def count(name, term):
        model.add_count(m.Count(
            name = name, expression = term, file_name = './react_data/seed_00001/' + name + '.dat',
            every_n_timesteps = 1))
    for n in ['A', 'B', 'X', 'C', 'S', 'T']:
        count(n, m.CountTerm(species_pattern = sp[n].inst()))
    count('B_inner', m.CountTerm(species_pattern = sp['B'].inst(), region = inner))
    count('rxn_abx', m.CountTerm(reaction_rule = model.find_reaction_rule('rxn_abx')))

    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './viz_data/seed_00001/Scene', every_n_timesteps = 1))
    return model


def saved_checkpoints():
    return sorted(os.listdir(CHECKPOINTS)) if os.path.isdir(CHECKPOINTS) else []


def call_from_timer_thread(function):
    # waits until the thread's call has returned, so the call is made during this iteration
    result = {}
    def body():
        try:
            function()
            result['returned'] = True
        except Exception as e:
            result['error'] = repr(e)
    timer = threading.Timer(0.01, body)
    timer.start()
    timer.join(60)
    assert result.get('returned'), 'The call from the timer thread failed: ' + str(result)


def run_mode(mode, checkpoint_dir):
    model = build_model()
    if mode == 'resumed':
        # as the checkpoint's model.py does
        model.config.append_to_count_output_data = True
        model.load_checkpoint(checkpoint_dir)
    model.initialize()
    acted = set()

    def rxn_callback(rxn_info, context):
        it = int(math.floor(rxn_info.time / TIME_STEP + 1e-6))
        if it not in [FROM_CALLBACK, FROM_THREAD] or it in acted:
            return
        acted.add(it)
        before = saved_checkpoints()
        def request():
            model.schedule_checkpoint(iteration = it, continue_simulation = True)
        if it == FROM_CALLBACK:
            request()
        else:
            call_from_timer_thread(request)
        assert saved_checkpoints() == before, \
            'schedule_checkpoint in iteration ' + str(it) + ' saved before it returned: ' + str(saved_checkpoints())

    model.register_reaction_callback(rxn_callback, None, model.find_reaction_rule('rxn_abx'))
    if mode == 'uninterrupted':
        # a resumed run gets this request from initialize()
        model.schedule_checkpoint(iteration = LATER, continue_simulation = True)
    first_iteration = model.config.initial_iteration
    model.run_iterations(TOTAL - first_iteration)
    model.end_simulation()
    expected = {it for it in [FROM_CALLBACK, FROM_THREAD] if it >= first_iteration}
    assert acted == expected, 'The callback acted in iterations ' + str(sorted(acted))


# ---- the same in tests 2718 and 2719 ----

def run_child(args, cwd):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + cwd + ':\n' + res.stdout + res.stderr


def files_under(root, sub):
    # without the bytecode Python writes on import
    res = set()
    for d, dirs, files in os.walk(os.path.join(root, sub)):
        dirs[:] = [x for x in dirs if x != '__pycache__']
        res.update(os.path.relpath(os.path.join(d, f), root) for f in files)
    return res


def frame_iteration(path):
    # Scene.ascii.<iteration>.dat
    return int(os.path.basename(path).split('.')[-2])


def compare_resumed_with_uninterrupted(resumed_dir, first_iteration):
    # count files, one row per iteration: the resume cut the copies back to the rows before
    # first_iteration, and the resumed run wrote the rest
    counts_u = files_under('.', 'react_data')
    counts_r = files_under(resumed_dir, 'react_data')
    assert counts_u == counts_r, \
        'The resumed run wrote other count files: ' + str(sorted(counts_r)) + ' instead of ' + str(sorted(counts_u))
    for f in sorted(counts_u):
        with open(f) as fu, open(os.path.join(resumed_dir, f)) as fr:
            rows_u = fu.read().splitlines()
            rows_r = fr.read().splitlines()
        assert len(rows_u) == TOTAL + 1, f + ' of the uninterrupted run has ' + str(len(rows_u)) + ' rows'
        assert rows_r == rows_u, \
            f + ' of the run resumed at iteration ' + str(first_iteration) + ' differs from the uninterrupted run\'s'

    # visualization files of the iterations from first_iteration on
    frames_u = {f for f in files_under('.', 'viz_data') if frame_iteration(f) >= first_iteration}
    frames_r = files_under(resumed_dir, 'viz_data')
    assert frames_u == frames_r, \
        'The run resumed at iteration ' + str(first_iteration) + ' wrote other frames.\nOnly uninterrupted: ' + \
        str(sorted(frames_u - frames_r)) + '\nOnly resumed: ' + str(sorted(frames_r - frames_u))

    # the checkpoints of the iterations after first_iteration
    checkpoints_u = {f for f in files_under('.', 'checkpoints')
                     if int(f.split(os.sep)[2][len('it_'):]) > first_iteration}
    checkpoints_r = files_under(resumed_dir, 'checkpoints')
    assert checkpoints_u and checkpoints_u == checkpoints_r, \
        'The run resumed at iteration ' + str(first_iteration) + ' saved other checkpoint files.\n' + \
        'Only uninterrupted: ' + str(sorted(checkpoints_u - checkpoints_r)) + \
        '\nOnly resumed: ' + str(sorted(checkpoints_r - checkpoints_u))

    differ = [f for f in sorted(counts_u | frames_u | checkpoints_u)
              if not filecmp.cmp(f, os.path.join(resumed_dir, f), shallow = False)]
    assert not differ, 'Files of the run resumed at iteration ' + str(first_iteration) + \
        ' that differ from the uninterrupted run:\n' + '\n'.join(differ)
    return len(counts_u) + len(frames_u) + len(checkpoints_u)


if __name__ == '__main__':
    if '--mode' in sys.argv:
        i = sys.argv.index('--mode')
        run_mode(sys.argv[i + 1], sys.argv[i + 2] if len(sys.argv) > i + 2 else None)
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    run_child([this_file, '--mode', 'uninterrupted'], '.')

    expected = ['it_' + str(FROM_CALLBACK + 1), 'it_' + str(FROM_THREAD + 1), 'it_' + str(LATER)]
    assert saved_checkpoints() == expected, \
        'The uninterrupted run saved ' + str(saved_checkpoints()) + ' instead of ' + str(expected)

    n = 0
    for first_iteration in [FROM_CALLBACK + 1, FROM_THREAD + 1]:
        resumed_dir = 'resumed_' + str(first_iteration)
        shutil.rmtree(resumed_dir, ignore_errors = True)
        os.makedirs(resumed_dir)
        shutil.copytree('react_data', os.path.join(resumed_dir, 'react_data'))
        checkpoint_dir = os.path.abspath(os.path.join(CHECKPOINTS, 'it_' + str(first_iteration)))
        run_child([this_file, '--mode', 'resumed', checkpoint_dir], resumed_dir)
        n += compare_resumed_with_uninterrupted(resumed_dir, first_iteration)

    print('Passed: the checkpoints were saved at iterations ' + str(expected) + ', and the runs resumed ' +
          'from the first two wrote ' + str(n) + ' count, visualization and checkpoint files as the ' +
          'uninterrupted run did.')
