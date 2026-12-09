#!/usr/bin/env python3

# A rate set on a resumed model before Model.initialize() applies from the checkpoint's
# iteration T exactly as a rate set between run_iterations calls at T of the uninterrupted run:
# initialize() builds the checkpoint's rules with the checkpoint's rates, restores the molecules,
# then applies the new rate as a set after initialize() does (decision 8B of 2026-12-08).
#
# Volume and surface molecules, closed 1 um box, 40 iterations of 1 us, T = 20:
# - a -> b at 1e4 /s (500 volume molecules a);
# - e + f -> g at 1e9 /M/s (1,000 volume molecules each);
# - c <-> d at 1e4 /s each way (200 volume molecules c);
# - sa -> sb at 1e4 /s (200 surface molecules sa on the box).
# Counts of each species and ASCII frames every iteration; a checkpoint at iteration 30.
#
# 'stopped' stops at its checkpoint of iteration T. Each case resumes a copy of it with
# build_model(), Model.load_checkpoint(), the case's change and initialize(), and runs an
# uninterrupted run that makes the same change between run_iterations calls at T. The resumed
# run must give the uninterrupted run's count files, frames and checkpoint of iteration 30, byte
# for byte; in the case of a table, whose model differs, the count files and frames. The case
# 'fwd_rate' resumes in the test's folder; the tester also compares its count files and last frame
# with ref_react_data_4 and ref_viz_data_4.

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

TOTAL = 40
SAVED = 20  # T: 'stopped' stops at its checkpoint of this iteration
LATER = 30  # a checkpoint of both runs after T
CHECKPOINT = os.path.join('checkpoints', 'seed_00001', 'it_' + str(SAVED))


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = TOTAL

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    sp = {}
    for n in ['a', 'b', 'c', 'd', 'e', 'f', 'g']:
        sp[n] = m.Species(name = n, diffusion_constant_3d = 1e-6)
    for n in ['sa', 'sb']:
        sp[n] = m.Species(name = n, diffusion_constant_2d = 1e-7)
    for s in sp.values():
        model.add_species(s)

    model.add_reaction_rule(m.ReactionRule(
        name = 'a_to_b', reactants = [sp['a'].inst()], products = [sp['b'].inst()], fwd_rate = 1e4))
    model.add_reaction_rule(m.ReactionRule(
        name = 'e_f', reactants = [sp['e'].inst(), sp['f'].inst()], products = [sp['g'].inst()],
        fwd_rate = 1e9))
    model.add_reaction_rule(m.ReactionRule(
        name = 'c_to_d', rev_name = 'd_to_c', reactants = [sp['c'].inst()], products = [sp['d'].inst()],
        fwd_rate = 1e4, rev_rate = 1e4))
    model.add_reaction_rule(m.ReactionRule(
        name = 'sa_to_sb', reactants = [sp['sa'].inst(orientation = m.Orientation.UP)],
        products = [sp['sb'].inst(orientation = m.Orientation.UP)], fwd_rate = 1e4))

    for n, number in [('a', 500), ('e', 1000), ('f', 1000), ('c', 200)]:
        model.add_release_site(m.ReleaseSite(
            name = 'rel_' + n, complex = sp[n].inst(), region = box, number_to_release = number))
    model.add_release_site(m.ReleaseSite(
        name = 'rel_sa', complex = sp['sa'].inst(orientation = m.Orientation.UP), region = box,
        number_to_release = 200))

    for n in sp:
        model.add_count(m.Count(
            name = n, expression = m.CountTerm(species_pattern = sp[n].inst()),
            file_name = './react_data/seed_00001/' + n + '.dat', every_n_timesteps = 1))
    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './viz_data/seed_00001/Scene', every_n_timesteps = 1))
    return model


# case: (the change of the resumed model before initialize(), the change of the uninterrupted
# run at T, whether the resumed model makes its change before Model.load_checkpoint())
def set_rates(model, values):
    for rule, attr, value in values:
        setattr(model.find_reaction_rule(rule), attr, value)

CASES = {
    'fwd_rate': ([('a_to_b', 'fwd_rate', 1e5)], [('a_to_b', 'fwd_rate', 1e5)], False),
    # a set of the value in force changes nothing
    'fwd_rate_same': ([('a_to_b', 'fwd_rate', 1e4)], [], False),
    'surface_rate': ([('sa_to_sb', 'fwd_rate', 1e5)], [('sa_to_sb', 'fwd_rate', 1e5)], False),
    'bimolecular_rate': ([('e_f', 'fwd_rate', 1e10)], [('e_f', 'fwd_rate', 1e10)], False),
    'rev_rate': ([('c_to_d', 'rev_rate', 1e5)], [('c_to_d', 'rev_rate', 1e5)], False),
    # the table's entry in force at T, with no entry after it
    'table_in_force': ([('a_to_b', 'variable_rate', [[0, 1e4], [10e-6, 1e5]])],
                       [('a_to_b', 'fwd_rate', 1e5)], False),
    # the checkpoint's rate is the one that the first set replaced
    'fwd_rate_set_twice': ([('a_to_b', 'fwd_rate', 1e6), ('a_to_b', 'fwd_rate', 1e5)],
                           [('a_to_b', 'fwd_rate', 1e5)], False),
    'fwd_rate_before_load': ([('a_to_b', 'fwd_rate', 1e5)], [('a_to_b', 'fwd_rate', 1e5)], True),
}


def run_stopped():
    model = build_model()
    model.initialize()
    model.schedule_checkpoint(iteration = SAVED, continue_simulation = False)
    model.run_iterations(TOTAL)
    model.end_simulation()


def run_uninterrupted(case):
    model = build_model()
    model.initialize()
    model.schedule_checkpoint(iteration = LATER, continue_simulation = True)
    model.run_iterations(SAVED)
    set_rates(model, CASES[case][1])
    model.run_iterations(TOTAL - SAVED)
    model.end_simulation()


def run_resumed(case):
    resumed_change, _, before_load = CASES[case]
    model = build_model()
    if before_load:
        set_rates(model, resumed_change)
    model.load_checkpoint(CHECKPOINT)
    if not before_load:
        set_rates(model, resumed_change)
    model.initialize()
    model.schedule_checkpoint(iteration = LATER, continue_simulation = True)
    model.run_iterations(TOTAL - SAVED)
    model.end_simulation()


def run_child(args, cwd):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + cwd + ':\n' + res.stdout + res.stderr
    return res.stdout


# the runs' models differ, a table against a fixed rate, so their checkpoints do too
MODELS_DIFFER = {'table_in_force'}


# count files, frames and the checkpoint of iteration LATER, without the bytecode Python writes
# on import
def output_files(root, with_checkpoint):
    res = set()
    subs = ['react_data', 'viz_data']
    if with_checkpoint:
        subs.append(os.path.join('checkpoints', 'seed_00001', 'it_' + str(LATER)))
    for sub in subs:
        for d, dirs, files in os.walk(os.path.join(root, sub)):
            dirs[:] = [x for x in dirs if x != '__pycache__']
            res.update(os.path.relpath(os.path.join(d, f), root) for f in files)
    return res


def compare(case, uninterrupted_dir, resumed_dir):
    files_u = output_files(uninterrupted_dir, case not in MODELS_DIFFER)
    files_r = output_files(resumed_dir, case not in MODELS_DIFFER)
    assert files_u == files_r, \
        'Case ' + case + ': the runs wrote different files.\nOnly uninterrupted: ' + \
        str(sorted(files_u - files_r)) + '\nOnly resumed: ' + str(sorted(files_r - files_u))
    differ = [f for f in sorted(files_u)
              if not filecmp.cmp(os.path.join(uninterrupted_dir, f), os.path.join(resumed_dir, f), shallow = False)]
    assert not differ, 'Case ' + case + ': files of the resumed run that differ from the uninterrupted run:\n' + \
        '\n'.join(differ)
    return len(files_u)


if __name__ == '__main__':
    if '--stopped' in sys.argv:
        run_stopped()
        sys.exit(0)
    if '--uninterrupted' in sys.argv:
        run_uninterrupted(sys.argv[sys.argv.index('--uninterrupted') + 1])
        sys.exit(0)
    if '--resumed' in sys.argv:
        run_resumed(sys.argv[sys.argv.index('--resumed') + 1])
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    shutil.rmtree('stopped', ignore_errors = True)
    os.makedirs('stopped')
    run_child([this_file, '--stopped'], 'stopped')
    assert os.path.isfile(os.path.join('stopped', CHECKPOINT, 'simulation_state.bin'))

    cases_dir = os.path.abspath('cases')
    shutil.rmtree(cases_dir, ignore_errors = True)
    for case in CASES:
        u = os.path.join(cases_dir, case, 'uninterrupted')
        os.makedirs(u)
        run_child([this_file, '--uninterrupted', case], u)
        if case == 'fwd_rate':
            # in the test's folder, for the tester's reference data
            for sub in ['react_data', 'viz_data', 'checkpoints', 'reports']:
                shutil.rmtree(sub, ignore_errors = True)
                if os.path.isdir(os.path.join('stopped', sub)):
                    shutil.copytree(os.path.join('stopped', sub), sub)
            r = '.'
        else:
            r = os.path.join(cases_dir, case, 'resumed')
            shutil.copytree('stopped', r)
        run_child([this_file, '--resumed', case], r)
        n = compare(case, u, r)
        print('Case ' + case + ': the resumed run wrote the uninterrupted run\'s ' + str(n) + ' files.')

    print('Passed: all ' + str(len(CASES)) + ' cases.')
