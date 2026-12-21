#!/usr/bin/env python3

# The example "Example: a coupled simulation" of mcell's page
# libmcell/documentation/features/checkpoint_and_resume.rst, run as the page's commands run it
# (decision 10A of 2026-12-21). example/ holds copies of the page's code blocks: model.py,
# customization.py, and the lines that the page shows for 'python3 model.py 13' (prints_stopped.txt)
# and for the resume (prints_resumed.txt); check_page.py checks that they equal the page's blocks.
#
# Volume molecules only: 5000 a and 5000 b react to c in a 1 um box, 40 iterations of 1 us, seed 1,
# counts of a, b and c in every iteration, frames every 10 iterations. A partner process, started
# with multiprocessing's spawn method, exchanges with MCell after each call of run_iterations(10):
# it gets the count of a and returns the rate of the reaction. With
# config.checkpoint_at_run_iterations_end, the checkpoint that a reaction callback asks for at its
# first reaction from 13 us on, in the call from 10 to 20, is saved at 20, where that call ends,
# with the partner's state, partner.json. The runs, each in a child process and a folder of its own:
# - 'uninterrupted': model.py, which runs all 40 iterations;
# - 'stopped': model.py 13, which stops at its checkpoint at 20; then, from the same folder, the
#   checkpoint's model.py, which resumes from it.
# The stopped run and the resume must print the page's lines in that order, the uninterrupted run
# the same five exchanges as both together, and no run a warning. The count files and frames of
# both folders must be identical, as the page's two diff commands show. The tester also compares
# the uninterrupted run's count files with ref_react_data_4.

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

EXAMPLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'example')
CHECKPOINTS = os.path.join('checkpoints', 'seed_00001')
CHECKPOINT = 'it_20'
EXCHANGE = 'exchange at iteration '


def run_model(d, args):
    # print() unbuffered, so that the output keeps the order of a terminal; no bytecode in the copies
    env = dict(os.environ, PYTHONUNBUFFERED = '1', PYTHONDONTWRITEBYTECODE = '1')
    res = subprocess.run([sys.executable] + args, cwd = d, env = env, capture_output = True, text = True)
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + d + ':\n' + res.stdout + res.stderr
    lines = res.stdout.splitlines() + res.stderr.splitlines()
    warnings = [l for l in lines if l.lower().startswith('warning:')]
    assert not warnings, ' '.join(args) + ' in ' + d + ' printed warnings:\n' + '\n'.join(warnings)
    return res.stdout.splitlines()


def expected(name):
    with open(os.path.join(EXAMPLE, name)) as f:
        return f.read().splitlines()


def check_in_order(expected_lines, out, what):
    # each expected line is a line of the output, and they come in this order
    i = 0
    for line in expected_lines:
        while i < len(out) and out[i] != line:
            i += 1
        assert i < len(out), what + ' did not print, in this order:\n' + line + '\nOutput:\n' + '\n'.join(out)
        i += 1


def files_under(root, sub):
    res = set()
    for d, dirs, files in os.walk(os.path.join(root, sub)):
        res.update(os.path.relpath(os.path.join(d, f), root) for f in files)
    return res


if __name__ == '__main__':
    for d in ['uninterrupted', 'stopped', 'react_data']:
        shutil.rmtree(d, ignore_errors = True)
    for d in ['uninterrupted', 'stopped']:
        os.mkdir(d)
        for f in ['model.py', 'customization.py']:
            shutil.copy(os.path.join(EXAMPLE, f), d)

    out_uninterrupted = run_model('uninterrupted', ['model.py'])
    assert not os.path.exists(os.path.join('uninterrupted', 'checkpoints')), 'uninterrupted saved a checkpoint'

    out_stopped = run_model('stopped', ['model.py', '13'])
    check_in_order(expected('prints_stopped.txt'), out_stopped, 'model.py 13')
    assert sorted(os.listdir(os.path.join('stopped', CHECKPOINTS))) == [CHECKPOINT], \
        'stopped saved ' + str(sorted(os.listdir(os.path.join('stopped', CHECKPOINTS))))
    with open(os.path.join('stopped', CHECKPOINTS, CHECKPOINT, 'partner.json')) as f:
        x = json.load(f)['x']

    out_resumed = run_model('stopped', [os.path.join(CHECKPOINTS, CHECKPOINT, 'model.py')])
    check_in_order(expected('prints_resumed.txt'), out_resumed, 'the resume')
    assert sorted(os.listdir(os.path.join('stopped', CHECKPOINTS))) == [CHECKPOINT], 'the resume saved a checkpoint'

    exchanges = [l for l in out_uninterrupted if l.startswith(EXCHANGE)]
    exchanges_stopped = [l for l in out_stopped + out_resumed if l.startswith(EXCHANGE)]
    assert len(exchanges) == 5 and exchanges == exchanges_stopped, \
        'The exchanges of uninterrupted:\n' + '\n'.join(exchanges) + '\nand of stopped and its resume:\n' + \
        '\n'.join(exchanges_stopped)

    # the page's diff commands
    for sub in ['react_data', 'viz_data']:
        files = files_under('uninterrupted', sub)
        assert files and files == files_under('stopped', sub), 'Other files in ' + sub + ': ' + \
            str(sorted(files)) + ' and ' + str(sorted(files_under('stopped', sub)))
        differ = [f for f in sorted(files)
                  if not filecmp.cmp(os.path.join('uninterrupted', f), os.path.join('stopped', f), shallow = False)]
        assert not differ, 'Files of the resumed run that differ from the uninterrupted run\'s:\n' + '\n'.join(differ)

    # for the tester's comparison with ref_react_data_4
    shutil.copytree(os.path.join('uninterrupted', 'react_data'), 'react_data')
    print('Passed: the checkpoint was saved at 20 with the partner\'s state x = ' + str(x) + ', and the run '
          'resumed from it printed the page\'s lines and wrote ' +
          str(len(files_under('uninterrupted', 'react_data') | files_under('uninterrupted', 'viz_data'))) +
          ' count files and frames identical to the uninterrupted run\'s.')
