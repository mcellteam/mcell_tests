#!/usr/bin/env python3

# When a checkpoint save that Model.schedule_checkpoint asked for raises an error,
# Model.run_iterations raises it at the start of that iteration, and the requests of that
# iteration that are not saved yet end with it. A script that catches the error can call
# Model.run_iterations again: the iteration runs from its start, and the checkpoints of later
# iterations are saved. (Before, the next scheduled save aborted the process: the failed save
# left the scheduler's group of checkpoint events open.)
#
# Volume molecules only: 100 A -> B in a closed 1 um box, 20 iterations of 1 us, seed 1.
# The run (a child process, in the folder 'run') asks for checkpoints into 'ckpt_dir' and into
# the default folder at iteration 5, and into the default folder at iteration 8. After these
# requests it puts a file of its own into 'ckpt_dir', so at iteration 5 the check of 'ckpt_dir'
# before the saves refuses it: Model.run_iterations raises RuntimeError, and neither checkpoint
# of iteration 5 is saved. The run catches the error and simulates the remaining 15 iterations;
# the checkpoint of iteration 8 is saved, and the count files equal those of a run without
# checkpoints (a child process in the folder 'ref').

import sys
import os
import shutil
import subprocess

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

ERROR = ('Model.schedule_checkpoint cannot save into ckpt_dir: the folder exists and is not an MCell ' +
         'checkpoint, and saving would replace it. Choose a custom_dir that does not exist yet or that ' +
         'holds a checkpoint.')

EXPECTED_LINES = [
    'Caught RuntimeError: ' + ERROR,
    'Saving scheduled checkpoint in iteration 8 into checkpoints/seed_00001/it_08/',
    'Saved checkpoint in iteration 8 into checkpoints/seed_00001/it_08/',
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


def run(with_error):
    model = build_model()
    model.initialize()
    if not with_error:
        n = model.run_iterations(TOTAL)
        assert n == TOTAL
        model.end_simulation()
        return

    model.schedule_checkpoint(5, True, 'ckpt_dir')
    model.schedule_checkpoint(5, True)
    model.schedule_checkpoint(8, True)
    os.makedirs('ckpt_dir')
    with open(os.path.join('ckpt_dir', 'own.txt'), 'w') as f:
        f.write('not a checkpoint\n')

    try:
        model.run_iterations(TOTAL)
        assert False, 'Model.run_iterations did not raise'
    except RuntimeError as e:
        print('Caught RuntimeError: ' + str(e), flush = True)
    n = model.run_iterations(TOTAL - 5)
    assert n == TOTAL - 5, 'The second call of Model.run_iterations simulated ' + str(n) + ' iterations'
    model.end_simulation()


def run_child(folder, mode):
    shutil.rmtree(folder, ignore_errors = True)
    os.makedirs(folder)
    res = subprocess.run([sys.executable, os.path.abspath(__file__), mode], cwd = folder,
                         capture_output = True, text = True)
    assert res.returncode == 0, 'The run in ' + folder + ' failed:\n' + res.stdout + res.stderr
    return res


def counts(folder):
    d = os.path.join(folder, 'react_data', 'seed_00001')
    res = {}
    for n in sorted(os.listdir(d)):
        with open(os.path.join(d, n), 'rb') as f:
            res[n] = f.read()
    return res


if __name__ == '__main__':
    if '--run-error' in sys.argv:
        run(True)
        sys.exit(0)
    if '--run-ref' in sys.argv:
        run(False)
        sys.exit(0)

    res = run_child('run', '--run-error')
    lines = [l for l in res.stdout.splitlines()
             if l.startswith('Caught ') or l.startswith('Saved ') or l.startswith('Saving ')]
    assert lines == EXPECTED_LINES, 'The run printed:\n' + '\n'.join(lines) + '\ninstead of:\n' + '\n'.join(EXPECTED_LINES)

    assert not os.path.exists(os.path.join('run', CHECKPOINTS, 'it_05')), 'it_05 was saved'
    assert os.listdir(os.path.join('run', 'ckpt_dir')) == ['own.txt'], 'ckpt_dir was changed'
    leftovers = [os.path.join(d, x) for d in ['run', os.path.join('run', CHECKPOINTS)]
                 for x in os.listdir(d) if x.startswith('.tmp_') or x.startswith('.old_')]
    assert not leftovers, 'Temporary folders were left: ' + str(leftovers)
    it_08 = os.path.join('run', CHECKPOINTS, 'it_08')
    assert os.path.getsize(os.path.join(it_08, 'simulation_state.bin')) > 0 and \
        os.path.isfile(os.path.join(it_08, 'model.py')), it_08 + ' is not a checkpoint'

    run_child('ref', '--run-ref')
    counts_run = counts('run')
    counts_ref = counts('ref')
    assert counts_run == counts_ref, 'The count files differ from those of the run without checkpoints'
    rows = len(counts_run['B.dat'].splitlines())
    assert rows == TOTAL + 1, 'B.dat has ' + str(rows) + ' rows'

    print('Passed: the error of the scheduled save at iteration 5 was caught, the run continued, ' +
          'the checkpoint of iteration 8 was saved, and the counts equal those of a run without checkpoints.')
