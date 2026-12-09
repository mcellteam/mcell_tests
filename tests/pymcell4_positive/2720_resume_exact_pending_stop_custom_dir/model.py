#!/usr/bin/env python3

# A checkpoint saves the checkpoint requests that are still pending in its simulation_state.bin,
# and Model.initialize() of a run resumed from it makes them again. A pending request with
# continue_simulation = False and a custom_dir must be kept so, also when the checkpoint is
# resumed through its own model.py.
#
# The model of test 2710 for 40 iterations, without callbacks: volume molecules A (1,000), B, X
# and C in a closed 1 um box 'box' with a transparent 0.4 um box 'inner' inside:
# A -> B + X, X -> 0, B + B -> C. Surface molecules S (300, on 'box'): S -> T, and B + S -> S.
# Shuffles every 5 iterations.
# Before the run, the model asks for two checkpoints:
# - iteration 10, continuing, into checkpoints/seed_00001/it_10;
# - iteration 20, stopping (continue_simulation has its default, False), into the folder
#   'stop_20'. The checkpoint of iteration 10 holds this request.
# The model runs twice, each in a child process:
# - 'uninterrupted', in the test's folder: Model.run_iterations returns after the save of
#   iteration 20, and Model.end_simulation follows, as in a checkpoint's model.py;
# - resumed from it_10 through that checkpoint's own model.py, in the subfolder resumed_10, which
#   starts with a copy of the uninterrupted run's count files; the resume cuts them back to their
#   sizes at iteration 10 (no run report there says that the run finished).
# The resumed run must leave the uninterrupted run's count files, write its visualization files
# from iteration 10 on, and save the same 'stop_20', byte for byte: its simulation_state.bin
# records the sizes of the count files. The tester also compares the uninterrupted run's count
# files and last frame with ref_react_data_4 and ref_viz_data_4.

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

TIME_STEP = 1e-6
TOTAL = 40
CONTINUING = 10  # a continuing checkpoint, into the default folder
STOPPING = 20    # a stopping checkpoint, into STOP_DIR
STOP_DIR = 'stop_20'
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


def run_uninterrupted():
    model = build_model()
    model.initialize()
    model.schedule_checkpoint(iteration = CONTINUING, continue_simulation = True)
    model.schedule_checkpoint(iteration = STOPPING, custom_dir = STOP_DIR)
    n = model.run_iterations(TOTAL)
    assert n == STOPPING, 'run_iterations simulated ' + str(n) + ' iterations instead of ' + str(STOPPING)
    model.end_simulation()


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
    # first_iteration, and the resumed run wrote the rest; the counts of the stopping
    # checkpoint's iteration are written only by a run resumed from it
    counts_u = files_under('.', 'react_data')
    counts_r = files_under(resumed_dir, 'react_data')
    assert counts_u == counts_r, \
        'The resumed run wrote other count files: ' + str(sorted(counts_r)) + ' instead of ' + str(sorted(counts_u))
    for f in sorted(counts_u):
        with open(f) as fu, open(os.path.join(resumed_dir, f)) as fr:
            rows_u = fu.read().splitlines()
            rows_r = fr.read().splitlines()
        assert len(rows_u) == STOPPING, f + ' of the uninterrupted run has ' + str(len(rows_u)) + ' rows'
        assert rows_r == rows_u, \
            f + ' of the run resumed at iteration ' + str(first_iteration) + ' differs from the uninterrupted run\'s'

    # visualization files of the iterations from first_iteration on
    frames_u = {f for f in files_under('.', 'viz_data') if frame_iteration(f) >= first_iteration}
    frames_r = files_under(resumed_dir, 'viz_data')
    assert frames_u == frames_r, \
        'The run resumed at iteration ' + str(first_iteration) + ' wrote other frames.\nOnly uninterrupted: ' + \
        str(sorted(frames_u - frames_r)) + '\nOnly resumed: ' + str(sorted(frames_r - frames_u))

    # the stopping checkpoint, and no other
    assert not os.path.exists(os.path.join(resumed_dir, 'checkpoints')), \
        'The resumed run saved into ' + os.path.join(resumed_dir, 'checkpoints')
    stop_u = files_under('.', STOP_DIR)
    stop_r = files_under(resumed_dir, STOP_DIR)
    assert stop_u and stop_u == stop_r, \
        'The resumed run saved other files into ' + STOP_DIR + '.\nOnly uninterrupted: ' + \
        str(sorted(stop_u - stop_r)) + '\nOnly resumed: ' + str(sorted(stop_r - stop_u))

    differ = [f for f in sorted(counts_u | frames_u | stop_u)
              if not filecmp.cmp(f, os.path.join(resumed_dir, f), shallow = False)]
    assert not differ, 'Files of the run resumed at iteration ' + str(first_iteration) + \
        ' that differ from the uninterrupted run:\n' + '\n'.join(differ)
    return len(counts_u) + len(frames_u) + len(stop_u)


if __name__ == '__main__':
    if '--uninterrupted' in sys.argv:
        run_uninterrupted()
        sys.exit(0)

    for d in [CHECKPOINTS, STOP_DIR, 'react_data', 'viz_data']:
        shutil.rmtree(d, ignore_errors = True)
    run_child([os.path.abspath(__file__), '--uninterrupted'], '.')

    saved = sorted(os.listdir(CHECKPOINTS)) if os.path.isdir(CHECKPOINTS) else []
    assert saved == ['it_' + str(CONTINUING)], 'The uninterrupted run saved ' + str(saved)
    assert os.path.isdir(STOP_DIR), 'The uninterrupted run didn\'t save ' + STOP_DIR

    resumed_dir = 'resumed_' + str(CONTINUING)
    shutil.rmtree(resumed_dir, ignore_errors = True)
    os.makedirs(resumed_dir)
    shutil.copytree('react_data', os.path.join(resumed_dir, 'react_data'))
    # the checkpoint's own model.py
    run_child([os.path.abspath(os.path.join(CHECKPOINTS, 'it_' + str(CONTINUING), 'model.py'))], resumed_dir)
    n = compare_resumed_with_uninterrupted(resumed_dir, CONTINUING)

    print('Passed: the run resumed through the model.py of the checkpoint of iteration ' + str(CONTINUING) +
          ' wrote ' + str(n) + ' count, visualization and checkpoint files as the uninterrupted run did.')
