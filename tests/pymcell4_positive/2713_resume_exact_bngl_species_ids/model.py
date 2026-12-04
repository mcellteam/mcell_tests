#!/usr/bin/env python3

# A resume from a checkpoint continues exactly like the uninterrupted run in a BNGL model whose
# species are created and removed during the run: the species table keeps their IDs, the next
# species ID and their flags (removable, instantiated), so species created after the resume get
# the uninterrupted run's IDs. CellBlender visualization writes molecules grouped by species ID.
#
# Volume molecules only: species.bngl in a closed 1 um box, A binds B, A changes state and B
# dimerizes, so complexes appear and disappear. Species cleanup every 7 iterations and reaction
# class cleanup every 5 remove species and reaction classes, which leaves gaps in the species IDs;
# at iteration 40 the IDs are 0-5, 10, 13 and 14. Shuffles every 5 iterations. 100 iterations of
# 1 us; the BNGL observables, and CellBlender and ASCII visualization, every iteration.
#
# The model runs three times, each in a child process:
# - 'uninterrupted', in a subfolder, with checkpoints at iterations 40 and 70 that continue;
# - 'stopped', in the test's folder, which stops at its checkpoint of iteration 40;
# - the checkpoint's own model.py, which resumes 'stopped' in the test's folder.
# The resumed run must give the uninterrupted run's count files, visualization files and
# checkpoints, byte for byte. The tester also compares its count files and last ASCII frame with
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

FIRST = 40  # 'stopped' stops at its checkpoint of this iteration
LATER = 70  # a checkpoint of both runs after the resume


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = 100
    model.config.molecules_order_random_shuffle_periodicity = 5
    model.config.species_cleanup_periodicity = 7
    model.config.reaction_class_cleanup_periodicity = 5

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    model.load_bngl(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), 'species.bngl'),
        observables_path_or_file = './react_data/seed_00001/', default_release_region = box)
    for c in model.counts:
        c.every_n_timesteps = 1

    for mode in [m.VizMode.CELLBLENDER, m.VizMode.ASCII]:
        model.add_viz_output(m.VizOutput(
            mode = mode, output_files_prefix = './viz_data/seed_00001/Scene', every_n_timesteps = 1))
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
