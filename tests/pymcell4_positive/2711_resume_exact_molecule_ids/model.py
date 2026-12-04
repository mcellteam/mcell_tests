#!/usr/bin/env python3

# A resume from a checkpoint gives new molecules the uninterrupted run's IDs: the next molecule
# ID is saved. Without it, a resume would take the largest saved ID + 1.
#
# Volume molecules only, closed 1 um box: 1,000 A -> B + X, X -> 0 within about 10 ns, so the
# newest molecule (an X) is usually gone when a checkpoint is saved. The checkpoint at iteration
# 101 follows the defragmentation at the end of iteration 100, which removed the defunct molecules:
# its largest saved ID is 2714 and the next ID 2716. 130 iterations of 1 us; counts and ASCII
# visualization (which lists molecule IDs) every 10 iterations.
#
# The model runs three times, each in a child process:
# - 'uninterrupted', in a subfolder, with checkpoints at iterations 101 and 120 that continue;
# - 'stopped', in the test's folder, which stops at its checkpoint of iteration 101;
# - the checkpoint's own model.py, which resumes 'stopped' in the test's folder.
# The resumed run must give the uninterrupted run's count files, visualization files and
# checkpoints, byte for byte. The tester also compares its count files and last frame with
# ref_react_data_4 and ref_viz_data_4.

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

FIRST = 101  # 'stopped' stops at its checkpoint of this iteration
LATER = 120  # a checkpoint of both runs after the resume


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = 130

    sp = {n: m.Species(name = n, diffusion_constant_3d = 1e-6) for n in 'ABX'}
    for s in sp.values():
        model.add_species(s)
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_abx', reactants = [sp['A'].inst()], products = [sp['B'].inst(), sp['X'].inst()],
        fwd_rate = 2e4))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_x', reactants = [sp['X'].inst()], products = [], fwd_rate = 1e8))

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_A', complex = sp['A'].inst(), region = box, number_to_release = 1000))

    for n in 'ABX':
        model.add_count(m.Count(
            name = n, expression = m.CountTerm(species_pattern = sp[n].inst()),
            file_name = './react_data/seed_00001/' + n + '.dat', every_n_timesteps = 10))
    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './viz_data/seed_00001/Scene', every_n_timesteps = 10))
    return model


def run_mode(mode):
    model = build_model()
    model.initialize()
    model.schedule_checkpoint(iteration = FIRST, continue_simulation = (mode == 'uninterrupted'))
    model.schedule_checkpoint(iteration = LATER, continue_simulation = True)
    model.run_iterations(model.config.total_iterations)
    model.end_simulation()


# ---- the same in tests 2710-2715 ----

def run_child(args, cwd):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + cwd + ':\n' + res.stdout + res.stderr


def output_files(root):
    # count, visualization and checkpoint files, without the bytecode Python writes on import
    res = set()
    for sub in ['react_data', 'viz_data', 'checkpoints']:
        for d, dirs, files in os.walk(os.path.join(root, sub)):
            dirs[:] = [x for x in dirs if x != '__pycache__']
            res.update(os.path.relpath(os.path.join(d, f), root) for f in files)
    return res


def compare_with_uninterrupted(uninterrupted_dir):
    files_u = output_files(uninterrupted_dir)
    files_r = output_files('.')
    assert files_u == files_r, \
        'The runs wrote different files.\nOnly uninterrupted: ' + str(sorted(files_u - files_r)) + \
        '\nOnly resumed: ' + str(sorted(files_r - files_u))
    differ = [f for f in sorted(files_u)
              if not filecmp.cmp(os.path.join(uninterrupted_dir, f), f, shallow = False)]
    assert not differ, 'Files of the resumed run that differ from the uninterrupted run:\n' + '\n'.join(differ)
    return len(files_u)


if __name__ == '__main__':
    if '--mode' in sys.argv:
        run_mode(sys.argv[sys.argv.index('--mode') + 1])
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    shutil.rmtree('uninterrupted', ignore_errors = True)
    os.makedirs('uninterrupted')
    run_child([this_file, '--mode', 'uninterrupted'], 'uninterrupted')
    run_child([this_file, '--mode', 'stopped'], '.')

    checkpoint_dir = m.run_utils.get_last_checkpoint_dir(1)
    assert checkpoint_dir, 'The stopped run saved no checkpoint'
    run_child([os.path.join(checkpoint_dir, 'model.py')], '.')

    n = compare_with_uninterrupted('uninterrupted')
    print('Passed: the resumed run wrote the uninterrupted run\'s ' + str(n) + ' count, visualization and checkpoint files.')
