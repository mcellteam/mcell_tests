#!/usr/bin/env python3

# Resuming a checkpoint of 1 million molecules stays close to the original run's peak memory: the
# state file is read in parts. (Checkpoints of the older format, with simulation_state.py, needed
# about 14 KB per molecule to resume.)
#
# Volume molecules only: 1,000,000 A in a closed 4 um box, A -> B at 1e3 /s, 10 iterations of
# 1 us, counts every iteration. The model runs three times, each in a child process whose peak
# resident memory is taken from os.wait4():
# - 'uninterrupted', in a subfolder, without a checkpoint;
# - 'stopped', in the test's folder, which saves a checkpoint at iteration 5 and stops;
# - the checkpoint's own model.py, which resumes 'stopped' in the test's folder.
# The resume's peak must be at most 10 % above the peak of 'stopped', and its count files must
# equal the uninterrupted run's. Needs os.wait4 (Linux, macOS).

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

CHECKPOINT_ITERATION = 5
MAX_PEAK_RATIO = 1.1


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = 10

    a = m.Species(name = 'A', diffusion_constant_3d = 1e-6)
    b = m.Species(name = 'B', diffusion_constant_3d = 1e-6)
    model.add_species(a)
    model.add_species(b)
    model.add_reaction_rule(m.ReactionRule(name = 'rxn_ab', reactants = [a.inst()], products = [b.inst()], fwd_rate = 1e3))
    box = m.geometry_utils.create_box('box', 4.0)
    model.add_geometry_object(box)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_A', complex = a.inst(), region = box, number_to_release = 1000000))
    for s in [a, b]:
        model.add_count(m.Count(
            name = s.name, expression = m.CountTerm(species_pattern = s.inst()),
            file_name = './react_data/seed_00001/' + s.name + '.dat', every_n_timesteps = 1))
    return model


def run_mode(mode):
    model = build_model()
    model.initialize()
    if mode == 'stopped':
        model.schedule_checkpoint(iteration = CHECKPOINT_ITERATION, continue_simulation = False)
    model.run_iterations(model.config.total_iterations)
    model.end_simulation()


def run_child(args, cwd):
    # returns the child's peak resident memory, in the units of ru_maxrss
    p = subprocess.Popen([sys.executable] + args, cwd = cwd, stdout = subprocess.PIPE, stderr = subprocess.STDOUT)
    out = p.stdout.read().decode(errors = 'replace')
    _, status, rusage = os.wait4(p.pid, 0)
    p.stdout.close()
    assert os.waitstatus_to_exitcode(status) == 0, ' '.join(args) + ' failed in ' + cwd + ':\n' + out
    return rusage.ru_maxrss


if __name__ == '__main__':
    if '--mode' in sys.argv:
        run_mode(sys.argv[sys.argv.index('--mode') + 1])
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    shutil.rmtree('uninterrupted', ignore_errors = True)
    os.makedirs('uninterrupted')
    peak_uninterrupted = run_child([this_file, '--mode', 'uninterrupted'], 'uninterrupted')
    peak_stopped = run_child([this_file, '--mode', 'stopped'], '.')

    checkpoint_dir = m.run_utils.get_last_checkpoint_dir(1)
    assert checkpoint_dir, 'The stopped run saved no checkpoint'
    peak_resumed = run_child([os.path.join(checkpoint_dir, 'model.py')], '.')

    print('Peak resident memory (ru_maxrss): uninterrupted ' + str(peak_uninterrupted) +
          ', stopped (with the save) ' + str(peak_stopped) + ', resumed ' + str(peak_resumed))
    assert peak_resumed <= MAX_PEAK_RATIO * peak_stopped, \
        'The resume needed more than ' + str(MAX_PEAK_RATIO) + ' times the original run\'s peak memory'

    for name in ['A.dat', 'B.dat']:
        f = os.path.join('react_data', 'seed_00001', name)
        assert filecmp.cmp(os.path.join('uninterrupted', f), f, shallow = False), \
            f + ' of the resumed run differs from the uninterrupted run\'s'

    print('Passed: the resume\'s peak memory is close to the original run\'s, and its counts are the uninterrupted run\'s.')
