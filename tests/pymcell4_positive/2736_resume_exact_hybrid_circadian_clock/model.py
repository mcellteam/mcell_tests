#!/usr/bin/env python3

# The hybrid circadian clock of examples/mcell4/hybrid_circadian_clock/mcell4_hybrid, stopped at a
# checkpoint and resumed, writes the uninterrupted run's results byte for byte. Its run loop keeps
# the copy number of R in Python as an ODE state, which custom_save_checkpoint saves into each
# checkpoint, and sets the rate of the unimolecular reaction A_to_AR (A -> AR) in every iteration.
#
# 'hybrid' is a copy of the example with 8000 iterations of 0.5 us instead of 500000, its model.py
# in the generated form, and the run loop of the example's model.py moved into customization.py:
# custom_init_and_run and custom_resume_and_run run it, and custom_config adds the reaction counts
# that it reads. Volume molecules only; the variant D10_all, seed 1.
# The model runs, each time in a child process, from a copy of 'hybrid'; each run asks for a
# continuing checkpoint at iteration 6500:
# - 'uninterrupted';
# - 'stopped', which also asks for a checkpoint at iteration 5000 that stops the simulation, and
#   then runs again from the same folder: the generated model.py resumes from it_5000 through the
#   checkpoint's model.py, which calls custom_resume_and_run, and Model.initialize() asks again for
#   the checkpoint at 6500.
# The resumed run must write the uninterrupted run's count files and R.dat, and save the same
# it_6500, its ode_state.json included, byte for byte. The only warning is the one of the resumed
# run about custom_config. The tester also compares the uninterrupted run's count files and R.dat
# with ref_react_data_4.

import sys
import os
import shutil
import subprocess
import filecmp

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if not MCELL_PATH:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

HYBRID = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hybrid')
STOP = 5000
LATER = 6500
CHECKPOINTS = os.path.join('checkpoints', 'seed_00001')


def run_model(d, extra_args = []):
    # no bytecode in the copies of the model
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE = '1')
    res = subprocess.run([sys.executable, 'model.py', '-seed', '1', 'D10_all'] + extra_args, cwd = d,
                         env = env, capture_output = True, text = True)
    assert res.returncode == 0, 'model.py ' + ' '.join(extra_args) + ' failed in ' + d + ':\n' + res.stdout + res.stderr
    return [l for l in res.stderr.splitlines() if l.startswith('warning: ')]


def files_under(root, sub):
    res = set()
    for d, dirs, files in os.walk(os.path.join(root, sub)):
        dirs[:] = [x for x in dirs if x != '__pycache__']
        res.update(os.path.relpath(os.path.join(d, f), root) for f in files)
    return res


if __name__ == '__main__':
    for d in ['uninterrupted', 'stopped', 'react_data']:
        shutil.rmtree(d, ignore_errors = True)
    for d in ['uninterrupted', 'stopped']:
        shutil.copytree(HYBRID, d, ignore = shutil.ignore_patterns('__pycache__'))

    warnings = run_model('uninterrupted')
    assert not warnings, 'uninterrupted printed warnings:\n' + '\n'.join(warnings)
    assert sorted(os.listdir(os.path.join('uninterrupted', CHECKPOINTS))) == ['it_' + str(LATER)]

    warnings = run_model('stopped', [str(STOP)])
    assert not warnings, 'stopped printed warnings:\n' + '\n'.join(warnings)
    assert sorted(os.listdir(os.path.join('stopped', CHECKPOINTS))) == ['it_' + str(STOP)]
    rows = len(open(os.path.join('stopped', 'react_data', 'seed_00001', 'R.dat')).read().splitlines())
    assert rows == STOP // 200, 'R.dat of stopped has ' + str(rows) + ' rows'

    warnings = run_model('stopped')
    checkpoint_dir = os.path.realpath(os.path.join('stopped', CHECKPOINTS, 'it_' + str(STOP)))
    expected = [
        'warning: custom_config of customization.py is not run when the simulation resumes from '
        'checkpoint ' + checkpoint_dir + ': the model is built from the checkpoint\'s files, which '
        'hold the changes that custom_config made. Make changes for the resumed run in '
        'custom_resume_and_run.']
    assert warnings == expected, 'The resumed run printed the warnings\n' + '\n'.join(warnings)
    assert sorted(os.listdir(os.path.join('stopped', CHECKPOINTS))) == ['it_' + str(STOP), 'it_' + str(LATER)]

    counts = files_under('uninterrupted', 'react_data')
    assert counts == files_under('stopped', 'react_data') and \
        os.path.join('react_data', 'seed_00001', 'R.dat') in counts, 'Other count files: ' + str(counts)
    later = files_under('uninterrupted', os.path.join(CHECKPOINTS, 'it_' + str(LATER)))
    assert later == files_under('stopped', os.path.join(CHECKPOINTS, 'it_' + str(LATER))) and \
        os.path.join(CHECKPOINTS, 'it_' + str(LATER), 'ode_state.json') in later, 'Other files in it_' + str(LATER)
    differ = [f for f in sorted(counts | later)
              if not filecmp.cmp(os.path.join('uninterrupted', f), os.path.join('stopped', f), shallow = False)]
    assert not differ, 'Files of the resumed run that differ from the uninterrupted run\'s:\n' + '\n'.join(differ)

    # for the tester's comparison with ref_react_data_4
    shutil.copytree(os.path.join('uninterrupted', 'react_data'), 'react_data')
    print('Passed: the run resumed at iteration ' + str(STOP) + ' wrote ' + str(len(counts | later)) +
          ' count and checkpoint files identical to the uninterrupted run\'s.')
