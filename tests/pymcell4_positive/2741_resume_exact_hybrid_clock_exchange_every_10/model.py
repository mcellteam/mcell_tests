#!/usr/bin/env python3

# The hybrid circadian clock of test 2736, exchanging with its ODE every 10 iterations, saves the
# checkpoint that a signal asks for in the middle of a call of run_iterations() at the end of that
# call, an exchange step, with config.checkpoint_at_run_iterations_end (decisions 1B and 9A of
# 2026-12-18); stopped there and resumed, it writes the uninterrupted run's results byte for byte.
#
# 'hybrid' is test 2736's copy of examples/mcell4/hybrid_circadian_clock/mcell4_hybrid (8000
# iterations of 0.5 us), whose customization.py here calls run_iterations(10) between exchanges,
# sets config.checkpoint_at_run_iterations_end in custom_config, and sends a signal from a molecule
# wall hit callback at the first wall hit of a molecule A from iteration 6705 on, when R, the ODE's
# state, is not 0 any more; its custom_save_checkpoint checks that each checkpoint is at an exchange
# step. Volume molecules only; the variant D10_all, seed 1. The model runs, each time in a child
# process, from a copy of 'hybrid'; each run asks for a continuing checkpoint at iteration 7500:
# - 'uninterrupted', with SIGUSR1, which continues;
# - 'stopped', with SIGUSR2, which stops the simulation at its checkpoint; it then runs again from
#   the same folder: the generated model.py resumes from that checkpoint through the checkpoint's
#   model.py, which calls custom_resume_and_run, and Model.initialize() asks again for the
#   checkpoint at 7500.
# Both runs send the signal in the same iteration, and save its checkpoint at the end of that
# call. The resumed run must write the uninterrupted run's count files and R.dat, and save the
# same checkpoints, their ode_state.json included, byte for byte. The only warning is the one of
# the resumed run about custom_config. The tester also compares the uninterrupted run's count
# files and R.dat with ref_react_data_4.

import sys
import os
import json
import shutil
import subprocess
import filecmp

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if not MCELL_PATH:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

HYBRID = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hybrid')
CALL = 10  # ODE_UPDATE_INTERVAL of customization.py
SIGNAL_ITERATION = 6705
LATER = 7500
CHECKPOINTS = os.path.join('checkpoints', 'seed_00001')


def run_model(d, extra_args = []):
    # no bytecode in the copies of the model
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE = '1')
    res = subprocess.run([sys.executable, 'model.py', '-seed', '1', 'D10_all'] + extra_args, cwd = d,
                         env = env, capture_output = True, text = True)
    assert res.returncode == 0, 'model.py ' + ' '.join(extra_args) + ' failed in ' + d + ':\n' + res.stdout + res.stderr
    return [l for l in res.stderr.splitlines() if l.startswith('warning: ')], res.stdout


def files_under(root, sub):
    res = set()
    for d, dirs, files in os.walk(os.path.join(root, sub)):
        dirs[:] = [x for x in dirs if x != '__pycache__']
        res.update(os.path.relpath(os.path.join(d, f), root) for f in files)
    return res


def ode_state(d, checkpoint):
    with open(os.path.join(d, CHECKPOINTS, checkpoint, 'ode_state.json')) as f:
        return json.load(f)


if __name__ == '__main__':
    for d in ['uninterrupted', 'stopped', 'react_data']:
        shutil.rmtree(d, ignore_errors = True)
    for d in ['uninterrupted', 'stopped']:
        shutil.copytree(HYBRID, d, ignore = shutil.ignore_patterns('__pycache__'))

    warnings, out = run_model('uninterrupted', ['SIGUSR1'])
    assert not warnings, 'uninterrupted printed warnings:\n' + '\n'.join(warnings)
    checkpoints = sorted(os.listdir(os.path.join('uninterrupted', CHECKPOINTS)))
    assert len(checkpoints) == 2 and checkpoints[1] == 'it_' + str(LATER), 'uninterrupted saved ' + str(checkpoints)
    at_signal = checkpoints[0]
    sent = ode_state('uninterrupted', at_signal)['signal_iteration']
    # sent in the middle of a call, saved at its end
    assert SIGNAL_ITERATION <= sent and sent % CALL != 0, 'the signal was sent in iteration ' + str(sent)
    assert at_signal == 'it_' + str((sent // CALL + 1) * CALL), 'the signal\'s checkpoint is ' + at_signal
    assert ode_state('uninterrupted', at_signal)['num_R'] != 0, 'R is 0 at ' + at_signal
    assert 'User signal SIGUSR1 detected' in out

    warnings, out = run_model('stopped', ['SIGUSR2'])
    assert not warnings, 'stopped printed warnings:\n' + '\n'.join(warnings)
    assert sorted(os.listdir(os.path.join('stopped', CHECKPOINTS))) == [at_signal], \
        'stopped saved ' + str(sorted(os.listdir(os.path.join('stopped', CHECKPOINTS))))
    assert ode_state('stopped', at_signal)['signal_iteration'] == sent
    assert 'User signal SIGUSR2 detected' in out
    assert 'simulation finished successfully, terminated with a checkpoint' in out

    warnings, out = run_model('stopped')
    checkpoint_dir = os.path.realpath(os.path.join('stopped', CHECKPOINTS, at_signal))
    expected = [
        'warning: custom_config of customization.py is not run when the simulation resumes from '
        'checkpoint ' + checkpoint_dir + ': the model is built from the checkpoint\'s files, which '
        'hold the changes that custom_config made. Make changes for the resumed run in '
        'custom_resume_and_run.']
    assert warnings == expected, 'The resumed run printed the warnings\n' + '\n'.join(warnings)
    assert sorted(os.listdir(os.path.join('stopped', CHECKPOINTS))) == [at_signal, 'it_' + str(LATER)]

    counts = files_under('uninterrupted', 'react_data')
    assert counts == files_under('stopped', 'react_data') and \
        os.path.join('react_data', 'seed_00001', 'R.dat') in counts, 'Other count files: ' + str(counts)
    saved = files_under('uninterrupted', CHECKPOINTS)
    assert saved == files_under('stopped', CHECKPOINTS) and \
        os.path.join(CHECKPOINTS, 'it_' + str(LATER), 'ode_state.json') in saved, 'Other checkpoint files'
    differ = [f for f in sorted(counts | saved)
              if not filecmp.cmp(os.path.join('uninterrupted', f), os.path.join('stopped', f), shallow = False)]
    assert not differ, 'Files of the resumed run that differ from the uninterrupted run\'s:\n' + '\n'.join(differ)

    # for the tester's comparison with ref_react_data_4
    shutil.copytree(os.path.join('uninterrupted', 'react_data'), 'react_data')
    print('Passed: the signal sent in iteration ' + str(sent) + ' saved ' + at_signal + ', and the run resumed '
          'from it wrote ' + str(len(counts | saved)) + ' count and checkpoint files identical to the '
          'uninterrupted run\'s.')
