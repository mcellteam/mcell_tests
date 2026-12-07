#!/usr/bin/env python3

# Model.register_checkpoint_callback: a registered function is called once for each checkpoint
# folder saved, whatever asked for it, after MCell has written its files into the temporary
# folder .tmp_<name> and before the folder gets its name, so the function's own files and
# folders end up in the checkpoint. It gets a CheckpointInfo and its context.
#
# Volume molecules only: 1000 A -> B in a closed 1 um box, 10 iterations of 1 us, seed 1.
# Reactions happen in every one of these iterations, so a reaction callback acts in a fixed
# iteration. In every mode, f1 is registered before Model.initialize() and f2 after it; each
# writes a file and a folder with a file into CheckpointInfo.dir. Each mode runs in a child
# process in its own folder and writes what the functions received into calls.json:
# - 'save': Model.save_checkpoint() between calls, after 4 iterations, saves it_04 at once;
#   called from a reaction callback in iteration 6, it is saved at the start of iteration 7.
# - 'together': requests for iteration 8, taken up in this order: schedule_checkpoint(8, True)
#   and schedule_checkpoint(8, False, 'final'), both before the run, and save_checkpoint()
#   from a reaction callback in iteration 7. it_08 serves the first and the third request,
#   'final' the second, which stops the simulation after both are saved. While it_08 is saved,
#   f1 registers f3, which is called from the next folder, 'final', on.
# - 'signals': a reaction callback sends SIGUSR1 in iteration 2 and SIGUSR2 in iteration 5;
#   the checkpoints are saved at the start of iterations 3 and 6, and the run stops at 6.
# - 'sigalrm' and 'sigalrm_continue': SIGALRM in iteration 3, with
#   config.continue_after_sigalrm False and True.

import sys
import os
import math
import json
import signal
import shutil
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
TOTAL = 10
CHECKPOINTS = 'checkpoints/seed_00001'
MCELL_FILES = {'geometry.py', 'instantiation.py', 'model.py', 'observables.py', 'simulation_state.bin',
               'subsystem.py'}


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
        name = 'rel_A', complex = model.find_species('A').inst(), region = box, number_to_release = 1000))
    for n in 'AB':
        model.add_count(m.Count(
            name = n, expression = m.CountTerm(species_pattern = model.find_species(n).inst()),
            every_n_timesteps = 1))
    return model


def run_mode(mode):
    model = build_model()
    if mode == 'sigalrm_continue':
        model.config.continue_after_sigalrm = True
    calls = []
    registered_f3 = []

    def make_function(name):
        def function(info, context):
            tmp_name = os.path.basename(info.dir)
            final_dir = os.path.join(os.path.dirname(info.dir), tmp_name[len('.tmp_'):])
            calls.append({
                'function': name,
                'context': context,
                'dir': info.dir,
                'iteration': info.iteration,
                'time_is_iteration_times_time_step': info.time == info.iteration * model.config.time_step,
                'continue_simulation': info.continue_simulation,
                'triggers': [t.name for t in info.triggers],
                'mcell_files_written': MCELL_FILES <= set(os.listdir(info.dir)),
                'final_folder_exists': os.path.exists(final_dir),
            })
            with open(os.path.join(info.dir, name + '.txt'), 'w') as f:
                f.write(name + ' ' + str(info.iteration) + '\n')
            os.makedirs(os.path.join(info.dir, name + '_dir'))
            with open(os.path.join(info.dir, name + '_dir', 'data.txt'), 'w') as f:
                f.write(name + '\n')
            if mode == 'together' and name == 'f1' and not registered_f3:
                model.register_checkpoint_callback(make_function('f3'), 'context of f3')
                registered_f3.append(True)
        return function

    model.register_checkpoint_callback(make_function('f1'), 'context of f1')
    model.initialize()
    model.register_checkpoint_callback(make_function('f2'), 'context of f2')

    # what a reaction callback does at the first reaction of an iteration
    actions = {}
    if mode == 'save':
        actions[6] = lambda: model.save_checkpoint()
    elif mode == 'together':
        actions[7] = lambda: model.save_checkpoint()
    elif mode == 'signals':
        actions[2] = lambda: signal.pthread_kill(threading.get_ident(), signal.SIGUSR1)
        actions[5] = lambda: signal.pthread_kill(threading.get_ident(), signal.SIGUSR2)
    else:
        actions[3] = lambda: signal.pthread_kill(threading.get_ident(), signal.SIGALRM)
    acted = []

    def rxn_callback(rxn_info, context):
        it = int(math.floor(rxn_info.time / TIME_STEP + 1e-6))
        if it in actions and it not in acted:
            acted.append(it)
            actions[it]()

    model.register_reaction_callback(rxn_callback, None, model.find_reaction_rule('rxn_ab'))

    simulated = []
    if mode == 'save':
        simulated.append(model.run_iterations(4))
        model.save_checkpoint()
        simulated.append(model.run_iterations(TOTAL - 4))
    else:
        if mode == 'together':
            model.schedule_checkpoint(8, True)
            model.schedule_checkpoint(8, False, 'final')
        simulated.append(model.run_iterations(TOTAL))
    model.end_simulation()

    with open('calls.json', 'w') as f:
        json.dump({'calls': calls, 'acted': acted, 'simulated': simulated}, f, indent = 1)


def call(function, iteration, triggers, continue_simulation, folder):
    tmp = os.path.join(os.path.dirname(folder), '.tmp_' + os.path.basename(folder))
    return {
        'function': function,
        'context': 'context of ' + function,
        'dir': tmp,
        'iteration': iteration,
        'time_is_iteration_times_time_step': True,
        'continue_simulation': continue_simulation,
        'triggers': triggers,
        'mcell_files_written': True,
        'final_folder_exists': False,
    }


def calls_of(functions, iteration, triggers, continue_simulation, folder):
    return [call(f, iteration, triggers, continue_simulation, folder) for f in functions]


EXPECTED = {
    'save': {
        'calls':
            calls_of(['f1', 'f2'], 4, ['SAVE_CHECKPOINT'], True, CHECKPOINTS + '/it_04') +
            calls_of(['f1', 'f2'], 7, ['SAVE_CHECKPOINT'], True, CHECKPOINTS + '/it_07'),
        'acted': [6],
        'simulated': [4, 6],
        'folders': [CHECKPOINTS + '/it_04', CHECKPOINTS + '/it_07'],
    },
    'together': {
        'calls':
            calls_of(['f1', 'f2'], 8, ['SCHEDULE_CHECKPOINT', 'SAVE_CHECKPOINT'], True, CHECKPOINTS + '/it_08') +
            calls_of(['f1', 'f2', 'f3'], 8, ['SCHEDULE_CHECKPOINT'], False, 'final'),
        'acted': [7],
        'simulated': [8],
        'folders': [CHECKPOINTS + '/it_08', 'final'],
    },
    'signals': {
        'calls':
            calls_of(['f1', 'f2'], 3, ['SIGUSR1'], True, CHECKPOINTS + '/it_03') +
            calls_of(['f1', 'f2'], 6, ['SIGUSR2'], False, CHECKPOINTS + '/it_06'),
        'acted': [2, 5],
        'simulated': [6],
        'folders': [CHECKPOINTS + '/it_03', CHECKPOINTS + '/it_06'],
    },
    'sigalrm': {
        'calls': calls_of(['f1', 'f2'], 4, ['SIGALRM'], False, CHECKPOINTS + '/it_04'),
        'acted': [3],
        'simulated': [4],
        'folders': [CHECKPOINTS + '/it_04'],
    },
    'sigalrm_continue': {
        'calls': calls_of(['f1', 'f2'], 4, ['SIGALRM'], True, CHECKPOINTS + '/it_04'),
        'acted': [3],
        'simulated': [TOTAL],
        'folders': [CHECKPOINTS + '/it_04'],
    },
}


def check_mode(mode):
    folder = mode
    shutil.rmtree(folder, ignore_errors = True)
    os.makedirs(folder)
    res = subprocess.run([sys.executable, os.path.abspath(__file__), '--mode', mode], cwd = folder,
                         capture_output = True, text = True)
    assert res.returncode == 0, 'Mode ' + mode + ' failed:\n' + res.stdout + res.stderr
    assert not [l for l in res.stderr.splitlines() if l.startswith('warning: ')], \
        'Mode ' + mode + ' printed warnings:\n' + res.stderr

    with open(os.path.join(folder, 'calls.json')) as f:
        got = json.load(f)
    expected = EXPECTED[mode]
    for key in ['calls', 'acted', 'simulated']:
        assert got[key] == expected[key], 'Mode ' + mode + ', ' + key + ':\n' + \
            json.dumps(got[key], indent = 1) + '\ninstead of:\n' + json.dumps(expected[key], indent = 1)

    # each folder holds MCell's files and those of the functions called for it, under its name
    for checkpoint in expected['folders']:
        tmp = os.path.join(os.path.dirname(checkpoint), '.tmp_' + os.path.basename(checkpoint))
        calls = [c for c in expected['calls'] if c['dir'] == tmp]
        d = os.path.join(folder, checkpoint)
        files = set()
        for root, dirs, names in os.walk(d):
            files.update(os.path.relpath(os.path.join(root, n), d) for n in names)
        expected_files = MCELL_FILES | {c['function'] + '.txt' for c in calls} | \
            {os.path.join(c['function'] + '_dir', 'data.txt') for c in calls}
        assert files == expected_files, \
            d + ' holds ' + str(sorted(files)) + ' instead of ' + str(sorted(expected_files))
        for c in calls:
            with open(os.path.join(d, c['function'] + '.txt')) as f:
                text = f.read()
            assert text == c['function'] + ' ' + str(c['iteration']) + '\n', \
                os.path.join(d, c['function'] + '.txt') + ' holds ' + repr(text)
    leftovers = []
    for root, dirs, names in os.walk(folder):
        leftovers += [os.path.join(root, x) for x in dirs if x.startswith('.tmp_') or x.startswith('.old_')]
    assert not leftovers, 'Mode ' + mode + ' left temporary folders: ' + str(leftovers)
    return len(got['calls'])


if __name__ == '__main__':
    if '--mode' in sys.argv:
        run_mode(sys.argv[sys.argv.index('--mode') + 1])
        sys.exit(0)

    n = 0
    for mode in ['save', 'together', 'signals', 'sigalrm', 'sigalrm_continue']:
        n += check_mode(mode)
    print('Passed: ' + str(n) + ' calls of the registered functions, for every trigger, with the expected ' +
          'CheckpointInfo, and their files in the saved checkpoints.')
