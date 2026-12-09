#!/usr/bin/env python3

# The outputs of a resumed run (count files and visualization frames) and the folders that
# checkpoints are saved into: what is refused, with an error that names the problem.
# - Model.initialize() of a model that loaded a checkpoint of iteration T refuses, before it
#   writes anything:
#   - a count file shorter than when the checkpoint was saved, also when the run finished;
#   - when the run report says that the run finished: count files longer than at the save,
#     frames at or after T, or both;
#   - with another seed than the checkpoint's (decisions 14A and 15B of 2026-12-08), a count that
#     writes a file of the checkpoint's seed, results that the new seed already has, and a count
#     file shorter than at the save; a visualization output that writes frames with a prefix of
#     the checkpoint's seed, the checkpoint's own without a seed folder or a new one (decision 6A
#     of their third round).
#   A resume refused later, because the model doesn't match the checkpoint, leaves the run
#   report, the count files and the frames of a run that didn't finish as they were.
# - Model.save_checkpoint and Model.schedule_checkpoint refuse a custom_dir that exists and is
#   neither empty nor a checkpoint, at the call and again at the save, and a custom_dir that is
#   the current working directory or contains it.
#
# Volume molecules only: 100 A -> B in a closed 1 um box, 20 iterations of 1 us, counts of A and
# B and ASCII frames every 2 iterations, all with their default file names. Three runs make the
# outputs that the cases start from, each in its own folder:
# - 'finished': saves a checkpoint at iteration 10 between calls of Model.run_iterations, then
#   runs to the end and calls Model.end_simulation();
# - 'stopped': saves the same checkpoint, and stops at a checkpoint of iteration 15, so its run
#   report says that it didn't finish;
# - 'stopped_viz': as 'stopped', with the frames' prefix ./viz/Scene, without a seed folder.
# Each case copies one of these folders, changes the copy, and runs a child process in it that
# builds the model as build_model() does with the case's changes.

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

TOTAL = 20
SAVED = 10    # the checkpoint that the cases resume
STOPPED = 15  # where the run 'stopped' stops
CHECKPOINT = os.path.join('checkpoints', 'seed_00001', 'it_' + str(SAVED))
COUNT_FILES = [os.path.join('react_data', 'seed_00001', n + '.dat') for n in 'AB']
VIZ_PREFIX = './viz/Scene'  # the frames' prefix of 'stopped_viz'


def build_model(seed = 1, time_step = 1e-6, count_file_of_seed_1 = False, viz_prefix = None):
    model = m.Model()
    model.config.time_step = time_step
    model.config.seed = seed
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
    if viz_prefix:
        model.add_viz_output(m.VizOutput(mode = m.VizMode.ASCII, output_files_prefix = viz_prefix,
                                         every_n_timesteps = 2))
    else:
        model.add_viz_output(m.VizOutput(mode = m.VizMode.ASCII, every_n_timesteps = 2))
    if count_file_of_seed_1:
        # a count added on the resume, which the checkpoint does not have
        model.add_count(m.Count(
            name = 'A2', expression = m.CountTerm(species_pattern = model.find_species('A').inst()),
            file_name = './react_data/seed_00001/A.dat'))
    return model


def run_finished():
    model = build_model()
    model.initialize()
    model.run_iterations(SAVED)
    model.save_checkpoint()
    model.run_iterations(TOTAL - SAVED)
    model.end_simulation()


def run_stopped(viz_prefix = None):
    model = build_model(viz_prefix = viz_prefix)
    model.initialize()
    model.run_iterations(SAVED)
    model.save_checkpoint()
    model.schedule_checkpoint(STOPPED)
    model.run_iterations(TOTAL - SAVED)
    model.end_simulation()


# the sizes of the count files at the save of iteration SAVED: one row per iteration, the rows of
# iterations 0 to SAVED - 1
def saved_size(folder, count_file):
    with open(os.path.join(folder, count_file), 'rb') as f:
        rows = f.read().splitlines(keepends = True)
    return sum(len(r) for r in rows[:SAVED])


# case: (folder copied, change of the copy, action, arguments of build_model, expected error)
# in the expected error, {dir} is the checkpoint of iteration SAVED in the copy, {size_A} the
# size of A.dat in the copy, and {saved_A} its size at the save
CASES = {
    'finished': ('finished', None, 'resume', {},
        'Checkpoint {dir} cannot be resumed with seed 1: according to reports/run_report_00001.txt, '
        'the run of seed 1 finished, and its results in ./react_data/seed_00001/A.dat, '
        './react_data/seed_00001/B.dat and in frames of ./viz_data/seed_00001/Scene go past '
        'iteration 10. Resuming would overwrite them. To keep them, resume with another Config.seed.'),
    'finished_counts': ('finished', 'remove_frames', 'resume', {},
        'Checkpoint {dir} cannot be resumed with seed 1: according to reports/run_report_00001.txt, '
        'the run of seed 1 finished, and its results in ./react_data/seed_00001/A.dat and '
        './react_data/seed_00001/B.dat go past iteration 10. Resuming would overwrite them. '
        'To keep them, resume with another Config.seed.'),
    'finished_frames': ('finished', 'cut_counts', 'resume', {},
        'Checkpoint {dir} cannot be resumed with seed 1: according to reports/run_report_00001.txt, '
        'the run of seed 1 finished, and its results in frames of ./viz_data/seed_00001/Scene go past '
        'iteration 10. Resuming would overwrite them. To keep them, resume with another Config.seed.'),
    'shorter': ('finished', 'shorten_A', 'resume', {},
        'Checkpoint {dir} cannot be resumed: ./react_data/seed_00001/A.dat has {size_A} bytes, fewer '
        'than the {saved_A} it had when the checkpoint was saved, so its rows before iteration 10 are '
        'incomplete. Restore the file from the run that saved the checkpoint.'),
    'other_seed_count_file_of_seed_1': ('stopped', None, 'resume', {'seed': 2, 'count_file_of_seed_1': True},
        'Checkpoint {dir} cannot be resumed with seed 2: count A2 writes ./react_data/seed_00001/A.dat, '
        'which holds results of seed 1. Give it another Count.file_name.'),
    'other_seed_has_results': ('stopped', 'seed_2_results', 'resume', {'seed': 2},
        'Checkpoint {dir} cannot be resumed with seed 2: seed 2 already has results in '
        'reports/run_report_00002.txt and ./react_data/seed_00002/A.dat. Resuming would overwrite them. '
        'Move them away, or resume with another Config.seed.'),
    'other_seed_shorter': ('stopped', 'shorten_A', 'resume', {'seed': 2},
        'Checkpoint {dir} cannot be resumed: ./react_data/seed_00001/A.dat has {size_A} bytes, fewer '
        'than the {saved_A} it had when the checkpoint was saved, so its rows before iteration 10 are '
        'incomplete. Restore the file from the run that saved the checkpoint.'),
    'other_seed_viz_prefix_without_seed': ('stopped_viz', None, 'resume', {'seed': 2, 'viz_prefix': VIZ_PREFIX},
        'Checkpoint {dir} cannot be resumed with seed 2: a visualization output writes frames with the '
        'prefix ./viz/Scene, which holds results of seed 1. Give it another VizOutput.output_files_prefix.'),
    'other_seed_viz_of_seed_1': ('stopped', None, 'resume_with_viz_of_seed_1', {'seed': 2},
        'Checkpoint {dir} cannot be resumed with seed 2: a visualization output writes frames with the '
        'prefix ./viz_data/seed_00001/Scene, which holds results of seed 1. Give it another '
        'VizOutput.output_files_prefix.'),
    'mismatch_changes_nothing': ('stopped', None, 'resume', {'time_step': 2e-6},
        'Checkpoint file {dir}/simulation_state.bin does not match the model, its time step is '
        '1e-06 s and the model\'s is 2e-06 s.'),
    'custom_dir_save': ('stopped', 'notes', 'save_into_notes', {},
        'Model.save_checkpoint cannot save into notes: the folder exists and is not an MCell '
        'checkpoint, and saving would replace it. Choose a custom_dir that does not exist yet or that '
        'holds a checkpoint.'),
    'custom_dir_schedule': ('stopped', 'notes', 'schedule_into_notes', {},
        'Model.schedule_checkpoint cannot save into notes: the folder exists and is not an MCell '
        'checkpoint, and saving would replace it. Choose a custom_dir that does not exist yet or that '
        'holds a checkpoint.'),
    'custom_dir_at_save': ('stopped', None, 'schedule_then_make_folder', {},
        'Model.schedule_checkpoint cannot save into later: the folder exists and is not an MCell '
        'checkpoint, and saving would replace it. Choose a custom_dir that does not exist yet or that '
        'holds a checkpoint.'),
    'custom_dir_current': ('stopped', None, 'save_into_current', {},
        'Model.save_checkpoint cannot save into ./: the folder exists and is not an MCell checkpoint, '
        'and saving would replace it. Choose a custom_dir that does not exist yet or that holds a '
        'checkpoint.'),
    'custom_dir_current_checkpoint': ('checkpoint', None, 'save_into_dot', {},
        'Model.save_checkpoint cannot save into .: the folder is the current working directory or '
        'contains it, and saving would replace it. Choose another custom_dir.'),
    'custom_dir_contains_current': ('checkpoint', 'subfolder', 'save_into_parent', {},
        'Model.schedule_checkpoint cannot save into ..: the folder is the current working directory or '
        'contains it, and saving would replace it. Choose another custom_dir.'),
}


def change_copy(change, d):
    if change == 'remove_frames':
        shutil.rmtree(os.path.join(d, 'viz_data'))
    elif change == 'cut_counts':
        for f in COUNT_FILES:
            os.truncate(os.path.join(d, f), saved_size(d, f))
    elif change == 'shorten_A':
        os.truncate(os.path.join(d, COUNT_FILES[0]), saved_size(d, COUNT_FILES[0]) - 1)
    elif change == 'notes':
        os.makedirs(os.path.join(d, 'notes'))
        with open(os.path.join(d, 'notes', 'notes.txt'), 'w') as f:
            f.write('not a checkpoint\n')
    elif change == 'subfolder':
        os.makedirs(os.path.join(d, 'sub'))
    elif change == 'seed_2_results':
        shutil.copy(os.path.join(d, 'reports', 'run_report_00001.txt'), os.path.join(d, 'reports', 'run_report_00002.txt'))
        os.makedirs(os.path.join(d, 'react_data', 'seed_00002'))
        shutil.copy(os.path.join(d, COUNT_FILES[0]), os.path.join(d, 'react_data', 'seed_00002', 'A.dat'))
    else:
        assert change is None


def child(case, checkpoint):
    action, kwargs = CASES[case][2], CASES[case][3]
    model = build_model(**kwargs)
    try:
        if action in ['resume', 'resume_with_viz_of_seed_1']:
            model.load_checkpoint(checkpoint)
            if action == 'resume_with_viz_of_seed_1':
                # a visualization output added after load_checkpoint(), so the checkpoint does not
                # have it
                model.add_viz_output(m.VizOutput(
                    mode = m.VizMode.ASCII, output_files_prefix = './viz_data/seed_00001/Scene',
                    every_n_timesteps = 2))
            model.initialize()
        else:
            model.initialize()
            if action == 'save_into_notes':
                model.save_checkpoint(custom_dir = 'notes')
            elif action == 'schedule_into_notes':
                model.schedule_checkpoint(5, True, 'notes')
            elif action == 'schedule_then_make_folder':
                # the folder doesn't exist at the call, the save refuses it
                model.schedule_checkpoint(5, True, 'later')
                os.makedirs('later')
                with open(os.path.join('later', 'notes.txt'), 'w') as f:
                    f.write('not a checkpoint\n')
                model.run_iterations(TOTAL)
            elif action == 'save_into_current':
                model.save_checkpoint(custom_dir = './')
            elif action == 'save_into_dot':
                model.save_checkpoint(custom_dir = '.')
            elif action == 'save_into_parent':
                model.schedule_checkpoint(5, True, '..')
            else:
                assert False, action
    except RuntimeError as e:
        print('REFUSED: ' + str(e))
        sys.stdout.flush()
        # without the teardown of a simulation that a refusal stopped in an iteration
        os._exit(0)
    print('NOT REFUSED')
    sys.stdout.flush()
    os._exit(1)


# the run report, the count files and the frames
def outputs_of(folder):
    res = {os.path.join('reports', 'run_report_00001.txt')}
    for sub in ['react_data', 'viz_data', 'viz']:
        for d, dirs, files in os.walk(os.path.join(folder, sub)):
            res.update(os.path.relpath(os.path.join(d, f), folder) for f in files)
    return res


def assert_outputs_unchanged(case, original, copy):
    files = outputs_of(original)
    assert files == outputs_of(copy), 'Case ' + case + ' changed which output files exist'
    differ = [f for f in sorted(files)
              if not filecmp.cmp(os.path.join(original, f), os.path.join(copy, f), shallow = False)]
    assert not differ, 'Case ' + case + ' changed output files: ' + str(differ)


def run_child(args, cwd):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + cwd + ':\n' + res.stdout + res.stderr
    return res.stdout


if __name__ == '__main__':
    if '--finished' in sys.argv:
        run_finished()
        sys.exit(0)
    if '--stopped' in sys.argv:
        run_stopped()
        sys.exit(0)
    if '--stopped_viz' in sys.argv:
        run_stopped(VIZ_PREFIX)
        sys.exit(0)
    if '--case' in sys.argv:
        i = sys.argv.index('--case')
        child(sys.argv[i + 1], sys.argv[i + 2])

    this_file = os.path.abspath(__file__)
    for run in ['finished', 'stopped', 'stopped_viz']:
        shutil.rmtree(run, ignore_errors = True)
        os.makedirs(run)
        run_child([this_file, '--' + run], run)
    assert os.path.isfile(os.path.join('finished', CHECKPOINT, 'simulation_state.bin'))
    # the frames of seed 1 that the resume with seed 2 would overwrite
    assert os.path.isfile(os.path.join('stopped_viz', 'viz', 'Scene.ascii.12.dat'))

    cases_dir = os.path.abspath('cases')
    shutil.rmtree(cases_dir, ignore_errors = True)
    for case, (source, change, _, _, expected) in CASES.items():
        d = os.path.join(cases_dir, case)
        if source == 'checkpoint':
            # the current working directory is a checkpoint
            shutil.copytree(os.path.join('stopped', CHECKPOINT), d)
        else:
            shutil.copytree(source, d)
        change_copy(change, d)
        checkpoint = os.path.join(d, CHECKPOINT)
        size_a = os.path.getsize(os.path.join(d, COUNT_FILES[0])) if source != 'checkpoint' else 0
        saved_a = saved_size(source, COUNT_FILES[0]) if source != 'checkpoint' else 0
        expected = expected.format(dir = checkpoint, size_A = size_a, saved_A = saved_a)

        run_dir = os.path.join(d, 'sub') if change == 'subfolder' else d
        before = None
        if case.startswith('other_seed_'):
            # the copy as the change left it
            shutil.copytree(d, d + '_before', ignore = shutil.ignore_patterns('__pycache__'))
            before = d + '_before'
        out = run_child([this_file, '--case', case, checkpoint], run_dir)
        assert 'REFUSED: ' + expected + '\n' in out, \
            'Case ' + case + ': expected\n  ' + expected + '\nbut the output was:\n' + out
        if case == 'mismatch_changes_nothing':
            # refused after the model was converted: the run report still says that the run of
            # 'stopped' didn't finish, its count files weren't cut and its frames not deleted
            assert_outputs_unchanged(case, source, d)
        if before:
            # nothing written, for seed 1 or seed 2
            assert_outputs_unchanged(case, before, d)
            assert not os.path.exists(os.path.join(d, 'react_data', 'seed_00002', 'B.dat'))
            assert os.path.exists(os.path.join(d, 'reports', 'run_report_00002.txt')) == \
                (change == 'seed_2_results')
        print('Refused as expected: ' + case)

    print('Passed: all ' + str(len(CASES)) + ' cases were refused with the expected error.')
