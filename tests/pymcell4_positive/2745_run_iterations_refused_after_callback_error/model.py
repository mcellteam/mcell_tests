#!/usr/bin/env python3

# An error in a reaction or wall-hit callback leaves the iteration half done: some of its
# molecules were simulated and others weren't. For a script that catches the error,
# Model.run_iterations, Model.save_checkpoint and Model.schedule_checkpoint refuse with
# RuntimeError, and Model.end_simulation only writes the count rows up to that iteration
# (decision 3A of 2026-12-21). Before, the simulation went on, with molecules that no longer
# moved or reacted, and nothing said so.
#
# 20 iterations of 1 us, seed 1, a closed 1 um box, volume and surface molecules:
# - volume: 1,000 A -> B at 2e4 /s, with a reaction callback, and a wall-hit callback for the hits
#   of A on the box;
# - surface: 200 S on the box; they diffuse.
# Counts and ASCII frames in every iteration, and a checkpoint at 5 that continues.
#
# Runs, each in a child process and a folder of its own:
# - 'uninterrupted': neither callback raises;
# - 'reaction' and 'wall_hit': this callback raises ValueError at its first call from 8 us on;
# - 'ctrl_c': the reaction callback gets Ctrl-C (SIGINT) there, so Python raises KeyboardInterrupt
#   in it;
# - 'return_value': the reaction callback returns an object without a truth value there, as a NumPy
#   array with several elements is, so MCell can't tell whether to cancel the reaction. Before, the
#   reaction went ahead, and the next callback failed with SystemError.
#   In these four, run_iterations(20) raises the callback's error, or that of its return value, then
#   run_iterations(1), save_checkpoint() and schedule_checkpoint(0) are refused, and
#   end_simulation() ends the run in the iteration of the error, 8. Their count files are the first
#   9 rows of those of 'uninterrupted' (iterations 0 to 8, counted before the molecules are
#   simulated), their frames are its frames 0 to 8, they have no other checkpoint than that of 5,
#   and the run report doesn't say that all iterations were finished;
# - the test's folder: a copy of the outputs of 'reaction', resumed from its checkpoint at 5 with
#   callbacks that don't raise: it must write the count files and frames of 'uninterrupted', byte
#   for byte.
# The tester compares the test folder's count files and last frame with ref_react_data_4 and
# ref_viz_data_4, written by 'uninterrupted'.

import sys
import os
import json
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

TOTAL = 20
CHECKPOINT = 5
RAISE_AT = 8  # the iteration
SEED_DIR = 'seed_00001'
CHECKPOINTS = os.path.join('checkpoints', SEED_DIR)
OUTCOMES = 'outcomes.json'
RUN_REPORT = os.path.join('reports', 'run_report_00001.txt')


def refused(method):
    return ['RuntimeError', 'Model.' + method + '() cannot be called after an error ended iteration 8 before it ' +
            'was complete. Model.end_simulation() writes the count rows up to this iteration.']


REFUSED = [refused('run_iterations'), refused('save_checkpoint'), refused('schedule_checkpoint')]
# the outcomes of the calls of each run: run_iterations(20), and after its error run_iterations(1),
# save_checkpoint() and schedule_checkpoint(0)
EXPECTED = {
    'uninterrupted': [['returned', 20]],
    'reaction': [['ValueError', 'raised by the reaction callback']] + REFUSED,
    'wall_hit': [['ValueError', 'raised by the wall-hit callback']] + REFUSED,
    'ctrl_c': [['KeyboardInterrupt', '']] + REFUSED,
    'return_value': [['ValueError', 'no truth value']] + REFUSED,
    '.': [['returned', 15]],
}


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = TOTAL

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    a = m.Species(name = 'A', diffusion_constant_3d = 1e-6)
    b = m.Species(name = 'B', diffusion_constant_3d = 1e-6)
    s = m.Species(name = 'S', diffusion_constant_2d = 1e-7)
    for sp in [a, b, s]:
        model.add_species(sp)
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_ab', reactants = [a.inst()], products = [b.inst()], fwd_rate = 2e4))
    model.add_release_site(m.ReleaseSite(
        name = 'rel_a', complex = a.inst(), region = box, number_to_release = 1000))
    model.add_release_site(m.ReleaseSite(
        name = 'rel_s', complex = s.inst(orientation = m.Orientation.UP), region = box, number_to_release = 200))
    for sp in [a, b, s]:
        model.add_count(m.Count(
            name = sp.name, expression = m.CountTerm(species_pattern = sp.inst()),
            file_name = './react_data/' + SEED_DIR + '/' + sp.name + '.dat', every_n_timesteps = 1))
    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './viz_data/' + SEED_DIR + '/Scene', every_n_timesteps = 1))
    return model


class NoTruthValue:
    def __bool__(self):
        raise ValueError('no truth value')


def on_reaction(info, mode):
    if info.time >= RAISE_AT * 1e-6:
        if mode == 'reaction':
            raise ValueError('raised by the reaction callback')
        if mode == 'ctrl_c':
            signal.raise_signal(signal.SIGINT)
        if mode == 'return_value':
            return NoTruthValue()


def on_wall_hit(info, mode):
    if mode == 'wall_hit' and info.time >= RAISE_AT * 1e-6:
        raise ValueError('raised by the wall-hit callback')


def outcome_of(call):
    try:
        return ['returned', call()]
    except (ValueError, RuntimeError, KeyboardInterrupt) as e:
        return [type(e).__name__, str(e)]


def run_mode(mode):
    model = build_model()
    if mode == '.':
        model.load_checkpoint(os.path.join(CHECKPOINTS, 'it_05'))
    model.initialize()
    model.register_reaction_callback(on_reaction, mode, model.find_reaction_rule('rxn_ab'))
    model.register_mol_wall_hit_callback(
        on_wall_hit, mode, model.find_geometry_object('box'), model.find_species('A'))

    if mode == '.':
        outcomes = [outcome_of(lambda: model.run_iterations(TOTAL - CHECKPOINT))]
    else:
        model.schedule_checkpoint(CHECKPOINT, True)
        outcomes = [outcome_of(lambda: model.run_iterations(TOTAL))]
        if mode != 'uninterrupted':
            outcomes.append(outcome_of(lambda: model.run_iterations(1)))
            outcomes.append(outcome_of(lambda: model.save_checkpoint()))
            outcomes.append(outcome_of(lambda: model.schedule_checkpoint(0, True)))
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
    with open(os.path.join(mode, OUTCOMES)) as f:
        outcomes = json.load(f)
    assert outcomes == EXPECTED[mode], mode + ': the calls gave ' + str(outcomes)
    return res.stdout


def files_of(root, sub):
    return sorted(os.listdir(os.path.join(root, sub, SEED_DIR)))


def read_lines(root, sub, name):
    with open(os.path.join(root, sub, SEED_DIR, name)) as f:
        return f.readlines()


# the last entry of the run report
def end_of_run(root):
    with open(os.path.join(root, RUN_REPORT)) as f:
        return [l for l in f.read().splitlines() if l.startswith('Simulation ')][-1]


if __name__ == '__main__':
    if '--mode' in sys.argv:
        run_mode(sys.argv[sys.argv.index('--mode') + 1])
        sys.exit(0)

    for d in ['uninterrupted', 'reaction', 'wall_hit', 'ctrl_c', 'return_value',
              'react_data', 'viz_data', 'checkpoints', 'reports']:
        if os.path.isdir(d):
            shutil.rmtree(d)

    out = run_child('uninterrupted')
    assert 'Iteration 20, simulation finished successfully\n' in out, out
    assert end_of_run('uninterrupted').endswith(', all iterations were finished.'), end_of_run('uninterrupted')
    counts = files_of('uninterrupted', 'react_data')
    frames = files_of('uninterrupted', 'viz_data')
    assert counts == ['A.dat', 'B.dat', 'S.dat'] and len(frames) == TOTAL + 1, str(counts + frames)

    for mode in ['reaction', 'wall_hit', 'ctrl_c', 'return_value']:
        out = run_child(mode)
        assert 'Iteration 8, simulation ended by an error\n' in out, mode + ':\n' + out
        assert 'simulation finished successfully' not in out, mode + ':\n' + out
        report = end_of_run(mode)
        assert report.startswith('Simulation ended at iteration 8 ') and \
            report.endswith(', terminated due to an error.'), mode + ': ' + report
        assert files_of(mode, 'react_data') == counts
        for name in counts:
            rows = read_lines(mode, 'react_data', name)
            assert rows == read_lines('uninterrupted', 'react_data', name)[:RAISE_AT + 1], \
                mode + ': ' + name + ' has\n' + ''.join(rows)
        assert files_of(mode, 'viz_data') == frames[:RAISE_AT + 1], mode + ' wrote ' + str(files_of(mode, 'viz_data'))
        for name in frames[:RAISE_AT + 1]:
            assert read_lines(mode, 'viz_data', name) == read_lines('uninterrupted', 'viz_data', name), \
                mode + ': ' + name + ' differs'
        assert files_of(mode, 'checkpoints') == ['it_05'], mode + ' has ' + str(files_of(mode, 'checkpoints'))

    # the checkpoint saved before the error, resumed in place
    for sub in ['react_data', 'viz_data', 'checkpoints', 'reports']:
        shutil.copytree(os.path.join('reaction', sub), sub)
    out = run_child('.')
    assert 'Iteration 20, simulation finished successfully\n' in out, out
    for sub, names in [('react_data', counts), ('viz_data', frames)]:
        assert files_of('.', sub) == names, 'the resumed run has ' + str(files_of('.', sub))
        differ = [n for n in names if not filecmp.cmp(
            os.path.join('uninterrupted', sub, SEED_DIR, n), os.path.join(sub, SEED_DIR, n), shallow = False)]
        assert differ == [], 'the resumed run wrote other files than uninterrupted:\n' + '\n'.join(differ)

    print('Passed')
