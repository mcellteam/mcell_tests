#!/usr/bin/env python3

# A checkpoint is written into a temporary folder and gets its name only when it is complete. A
# save replaces a folder with the same name: the default folder checkpoints/seed_<SEED>/it_<N>
# always, a custom_dir when it is empty or holds a checkpoint. It deletes the temporary folders
# .tmp_<name> and .old_<name> that a killed save of the same folder left. Every save prints
# "Saved checkpoint in iteration N into <folder>" after the rename; the files are written under
# the temporary name.
#
# Volume molecules only: 100 A -> B in a closed 1 um box, 20 iterations of 1 us. Before the run,
# the folder holds what earlier runs left:
# - checkpoints/seed_00001/it_05 with a file of its own, and the leftovers .tmp_it_05 and
#   .old_it_05 next to it;
# - the empty folder 'empty_dir', and 'ckpt_dir', which holds a checkpoint's simulation_state.bin
#   and a file of its own.
# The run (a child process) saves:
# - Model.save_checkpoint() between calls of Model.run_iterations, at iteration 5;
# - Model.save_checkpoint(custom_dir = 'empty_dir'), also at iteration 5;
# - Model.schedule_checkpoint(8, True, 'ckpt_dir');
# - Model.schedule_checkpoint(10), which stops the run;
# - a checkpoint requested by SIGUSR1 before the next call, saved at iteration 11;
# - Model.save_checkpoint(custom_dir = 'from_callback') in a reaction callback of iteration 12,
#   saved at the start of iteration 13.

import sys
import os
import shutil
import signal
import subprocess
import threading

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TIME_STEP = 1e-6
TOTAL = 20
CHECKPOINTS = os.path.join('checkpoints', 'seed_00001')

# the lines the run must print, in this order
EXPECTED_LINES = [
    'Saved checkpoint in iteration 5 into checkpoints/seed_00001/it_05/',
    'Saved checkpoint in iteration 5 into empty_dir',
    'Saving scheduled checkpoint in iteration 8 into ckpt_dir',
    'Saved checkpoint in iteration 8 into ckpt_dir',
    'Saving scheduled checkpoint in iteration 10 into checkpoints/seed_00001/it_10/',
    'Saved checkpoint in iteration 10 into checkpoints/seed_00001/it_10/',
    'Saving scheduled checkpoint in iteration 11 into checkpoints/seed_00001/it_11/',
    'Saved checkpoint in iteration 11 into checkpoints/seed_00001/it_11/',
    'Saving scheduled checkpoint in iteration 13 into from_callback',
    'Saved checkpoint in iteration 13 into from_callback',
]


def build_model():
    model = m.Model()
    model.config.time_step = TIME_STEP
    model.config.seed = 1
    model.config.total_iterations = TOTAL

    for n in 'AB':
        model.add_species(m.Species(name = n, diffusion_constant_3d = 1e-6))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_ab', reactants = [model.find_species('A').inst()],
        products = [model.find_species('B').inst()], fwd_rate = 1e5))

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_A', complex = model.find_species('A').inst(), region = box, number_to_release = 100))
    for n in 'AB':
        model.add_count(m.Count(
            name = n, expression = m.CountTerm(species_pattern = model.find_species(n).inst()),
            every_n_timesteps = 1))
    return model


def save_from_callback(info, context):
    if not context['saved'] and info.time >= 12 * TIME_STEP:
        context['model'].save_checkpoint(custom_dir = 'from_callback')
        context['saved'] = True


def run():
    model = build_model()
    model.initialize()
    model.register_reaction_callback(
        save_from_callback, {'model': model, 'saved': False}, model.find_reaction_rule('rxn_ab'))

    model.run_iterations(5)
    model.save_checkpoint()
    model.save_checkpoint(custom_dir = 'empty_dir')
    model.schedule_checkpoint(8, True, 'ckpt_dir')
    model.schedule_checkpoint(10)
    n = model.run_iterations(TOTAL - 5)
    assert n == 5, 'run_iterations simulated ' + str(n) + ' iterations instead of 5'
    # handled at the start of the next call
    signal.pthread_kill(threading.get_ident(), signal.SIGUSR1)
    model.run_iterations(TOTAL - 10)
    model.end_simulation()


def leave(path, text):
    os.makedirs(os.path.dirname(path), exist_ok = True)
    with open(path, 'w') as f:
        f.write(text)


def assert_checkpoint(folder):
    assert os.path.getsize(os.path.join(folder, 'simulation_state.bin')) > 0 and \
        os.path.isfile(os.path.join(folder, 'model.py')), folder + ' is not a checkpoint'
    assert not os.path.exists(os.path.join(folder, 'own.txt')), \
        'The file that was in ' + folder + ' before the save is still there'


if __name__ == '__main__':
    if '--run' in sys.argv:
        run()
        sys.exit(0)

    shutil.rmtree('run', ignore_errors = True)
    leave(os.path.join('run', CHECKPOINTS, 'it_05', 'own.txt'), 'of an earlier run\n')
    leave(os.path.join('run', CHECKPOINTS, '.tmp_it_05', 'model.py'), 'left by a killed save\n')
    leave(os.path.join('run', CHECKPOINTS, '.old_it_05', 'model.py'), 'left by a killed save\n')
    os.makedirs(os.path.join('run', 'empty_dir'))
    leave(os.path.join('run', 'ckpt_dir', 'simulation_state.bin'), '')
    leave(os.path.join('run', 'ckpt_dir', 'own.txt'), 'of an earlier run\n')

    res = subprocess.run([sys.executable, os.path.abspath(__file__), '--run'], cwd = 'run',
                         capture_output = True, text = True)
    assert res.returncode == 0, 'The run failed:\n' + res.stdout + res.stderr

    lines = [l for l in res.stdout.splitlines() if l.startswith('Saved ') or l.startswith('Saving ')]
    assert lines == EXPECTED_LINES, 'The run printed:\n' + '\n'.join(lines) + '\ninstead of:\n' + '\n'.join(EXPECTED_LINES)
    # the files are written under the temporary name
    for line in ['Generating file checkpoints/seed_00001/.tmp_it_05/model.py.',
                 'Generating file .tmp_empty_dir/model.py.']:
        assert line + '\n' in res.stdout, 'The run did not print ' + line

    for folder in [os.path.join(CHECKPOINTS, 'it_' + it) for it in ['05', '10', '11']] + \
            ['empty_dir', 'ckpt_dir', 'from_callback']:
        assert_checkpoint(os.path.join('run', folder))
    leftovers = [os.path.join(d, x) for d in ['run', os.path.join('run', CHECKPOINTS)]
                 for x in os.listdir(d) if x.startswith('.tmp_') or x.startswith('.old_')]
    assert not leftovers, 'Temporary folders were left: ' + str(leftovers)

    print('Passed: ' + str(len(EXPECTED_LINES)) + ' lines printed, 6 folders saved and replaced, no temporary folder left.')
