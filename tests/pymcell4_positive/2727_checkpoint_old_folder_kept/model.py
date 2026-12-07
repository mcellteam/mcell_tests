#!/usr/bin/env python3

# A save replaces an existing checkpoint folder <name>: it renames it to .old_<name>, gives the
# new checkpoint the name, and deletes .old_<name>. When .old_<name> cannot be deleted, the save
# is done all the same: a warning says so, the save prints its "Saved checkpoint" line, and the
# run goes on. The next save into <name> deletes .old_<name> first, and while it still cannot,
# that save fails with RuntimeError before it writes anything.
#
# Here the old checkpoint folders are write-protected in a writable parent folder: the rename
# moves them, but their files cannot be deleted. Root ignores the write protection, and other
# systems were not tried, so the test runs only on Linux and not as root.
#
# Volume molecules only: 100 A -> B in a closed 1 um box, 20 iterations of 1 us, seed 1.
# Each run is a child process in the folder 'run'; each saves checkpoints/seed_00001/it_05
# (Model.schedule_checkpoint(5, True)) and it_07 (Model.save_checkpoint() after 7 iterations):
# 1. saves both; a file of its own is then put into each, and both are write-protected;
# 2. each save prints the warning and its "Saved checkpoint" line, and the run finishes; it_05
#    and it_07 hold the new checkpoints, .old_it_05 and .old_it_07 the old ones; the count files
#    equal those of run 1;
# 3. the save at iteration 5 fails before it writes anything: it_05 stays as run 2 left it;
# 4. with .old_it_05 and .old_it_07 writable again, both saves delete them and succeed.

import sys
import os
import shutil
import stat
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


def run():
    model = build_model()
    model.initialize()
    model.schedule_checkpoint(5, True)
    model.run_iterations(7)
    model.save_checkpoint()
    model.run_iterations(TOTAL - 7)
    model.end_simulation()


def run_child():
    return subprocess.run([sys.executable, os.path.abspath(__file__), '--run'], cwd = 'run',
                          capture_output = True, text = True)


def set_writable(path, writable):
    for root, dirs, files in os.walk(path):
        for name in [root] + [os.path.join(root, f) for f in files]:
            mode = os.stat(name).st_mode
            os.chmod(name, mode | stat.S_IWUSR if writable else mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def read(path):
    with open(path, 'rb') as f:
        return f.read()


def warning(it):
    folder = 'checkpoints/seed_00001/it_' + it + '/'
    return ('warning: Checkpoint saved into ' + folder + ', but the checkpoint it replaced could not be ' +
            'deleted (Permission denied) and stays in checkpoints/seed_00001/.old_it_' + it + '. The next ' +
            'save into ' + folder + ' deletes it first and fails if it still cannot.')


SAVED_LINES = [
    'Saving scheduled checkpoint in iteration 5 into checkpoints/seed_00001/it_05/',
    'Saved checkpoint in iteration 5 into checkpoints/seed_00001/it_05/',
    'Saved checkpoint in iteration 7 into checkpoints/seed_00001/it_07/',
]


def saved_lines(res):
    return [l for l in res.stdout.splitlines() if l.startswith('Saved ') or l.startswith('Saving ')]


def counts():
    d = os.path.join('run', 'react_data', 'seed_00001')
    return {n: read(os.path.join(d, n)) for n in sorted(os.listdir(d))}


def check():
    ck = os.path.join('run', CHECKPOINTS)
    its = ['05', '07']

    # 1.
    res = run_child()
    assert res.returncode == 0, 'Run 1 failed:\n' + res.stdout + res.stderr
    counts_1 = counts()
    for it in its:
        with open(os.path.join(ck, 'it_' + it, 'own.txt'), 'w') as f:
            f.write('of run 1\n')
        set_writable(os.path.join(ck, 'it_' + it), False)

    # 2.
    res = run_child()
    assert res.returncode == 0, 'Run 2 failed:\n' + res.stdout + res.stderr
    for it in its:
        assert warning(it) + '\n' in res.stderr, 'Run 2 did not warn:\n' + warning(it) + '\nIts stderr:\n' + res.stderr
    assert saved_lines(res) == SAVED_LINES, 'Run 2 printed:\n' + '\n'.join(saved_lines(res))
    for it in its:
        new = os.path.join(ck, 'it_' + it)
        old = os.path.join(ck, '.old_it_' + it)
        assert os.path.getsize(os.path.join(new, 'simulation_state.bin')) > 0 and \
            not os.path.exists(os.path.join(new, 'own.txt')), new + ' does not hold the new checkpoint'
        assert read(os.path.join(old, 'own.txt')) == b'of run 1\n' and \
            os.path.getsize(os.path.join(old, 'simulation_state.bin')) > 0, old + ' does not hold the old checkpoint'
    assert counts() == counts_1, 'The count files of run 2 differ from those of run 1'
    state_2 = read(os.path.join(ck, 'it_05', 'simulation_state.bin'))

    # 3.
    res = run_child()
    error = 'RuntimeError: Could not delete checkpoints/seed_00001/.old_it_05: Permission denied.'
    assert res.returncode != 0 and error + '\n' in res.stderr, \
        'Run 3 did not fail with:\n' + error + '\nIts output:\n' + res.stdout + res.stderr
    assert not any(l.startswith('Saved ') for l in saved_lines(res)), 'Run 3 saved a checkpoint'
    assert not os.path.exists(os.path.join(ck, '.tmp_it_05')), 'Run 3 wrote .tmp_it_05'
    assert read(os.path.join(ck, 'it_05', 'simulation_state.bin')) == state_2, 'Run 3 changed it_05'

    # 4.
    for it in its:
        set_writable(os.path.join(ck, '.old_it_' + it), True)
    res = run_child()
    assert res.returncode == 0, 'Run 4 failed:\n' + res.stdout + res.stderr
    assert 'warning: Checkpoint saved' not in res.stderr, 'Run 4 warned:\n' + res.stderr
    assert saved_lines(res) == SAVED_LINES, 'Run 4 printed:\n' + '\n'.join(saved_lines(res))
    leftovers = [x for x in os.listdir(ck) if x.startswith('.tmp_') or x.startswith('.old_')]
    assert not leftovers, 'Run 4 left: ' + str(leftovers)
    assert counts() == counts_1, 'The count files of run 4 differ from those of run 1'


if __name__ == '__main__':
    if '--run' in sys.argv:
        run()
        sys.exit(0)

    if not sys.platform.startswith('linux') or os.geteuid() == 0:
        print('Skipped: needs Linux and a user other than root, who ignores the write protection.')
        sys.exit(0)

    if os.path.exists('run'):
        set_writable('run', True)
        shutil.rmtree('run')
    os.makedirs('run')
    try:
        check()
    finally:
        # so that the folder can be deleted
        set_writable('run', True)

    print('Passed: the saves over write-protected checkpoints warned and kept the old folders, ' +
          'the next save failed before writing, and the save after they were made writable deleted them.')
