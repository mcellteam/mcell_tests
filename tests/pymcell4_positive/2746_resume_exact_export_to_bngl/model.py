#!/usr/bin/env python3

# Model.export_to_bngl gives the same text in a run that was resumed from a checkpoint as in the
# uninterrupted run, right after the resume and at the end, when the saved run had created species
# in the model's compartments.
#
# Volume and surface molecules: compartments.bngl has the compartments EC, PM and CP, and the run
# creates species in each of them. A in CP changes its state and becomes C, L in EC binds R in PM,
# R changes its state, and S in PM becomes T. 40 iterations of 1 us.
#
# The model runs three times, each in a child process:
# - 'uninterrupted', in a subfolder, with a checkpoint at iteration 20 that continues;
# - 'stopped', in the test's folder, which stops at its checkpoint of iteration 20;
# - 'resumed', in the test's folder, which loads that checkpoint.
# The exports must be the same byte for byte, and so must the count and visualization files. The
# tester also compares the resumed run's count files and last frame with ref_react_data_4 and
# ref_viz_data_4.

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

SAVED = 20  # the iteration of the checkpoint
TOTAL = 40

COMPARTMENTS = ['EC 3 VOLUME_EC', 'PM 2 AREA_PM * THICKNESS EC', 'CP 3 VOLUME_CP PM']


def export(model, name):
    for method in [m.BNGSimulationMethod.ODE, m.BNGSimulationMethod.SSA]:
        model.export_to_bngl('export_' + name + '_' + method.name + '.bngl', method)


def run_mode(mode):
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = TOTAL
    model.load_bngl(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), 'compartments.bngl'),
        observables_path_or_file = './react_data/seed_00001/')
    for c in model.counts:
        c.every_n_timesteps = 1
    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './viz_data/seed_00001/Scene', every_n_timesteps = 5))

    if mode == 'resumed':
        model.load_checkpoint(m.run_utils.get_last_checkpoint_dir(1))
    model.initialize()
    if mode != 'resumed':
        model.schedule_checkpoint(iteration = SAVED, continue_simulation = (mode == 'uninterrupted'))
        model.run_iterations(SAVED)
    if mode != 'stopped':
        export(model, 'at_checkpoint')
        model.run_iterations(TOTAL - SAVED)
        export(model, 'at_end')
        # the saved run must have created species in each compartment, else this tests nothing
        names = {model.get_species_name(model.get_molecule(i).species_id) for i in model.get_molecule_ids()}
        assert {'C@CP', 'T@PM'} <= names and any('L(r!1)' in n for n in names), names
    model.end_simulation()


def run_child(mode, cwd):
    res = subprocess.run([sys.executable, os.path.abspath(__file__), '--mode', mode],
        cwd = cwd, capture_output = True, text = True)
    assert res.returncode == 0, mode + ' failed with ' + str(res.returncode) + ':\n' + res.stdout + res.stderr


def output_files(root):
    res = {f for f in os.listdir(root) if f.startswith('export_')}
    for sub in ['react_data', 'viz_data']:
        for d, _, files in os.walk(os.path.join(root, sub)):
            res.update(os.path.relpath(os.path.join(d, f), root) for f in files)
    return res


def section(path, name):
    with open(path) as f:
        lines = [line.strip() for line in f]
    return lines[lines.index('begin ' + name) + 1 : lines.index('end ' + name)]


if __name__ == '__main__':
    if '--mode' in sys.argv:
        run_mode(sys.argv[sys.argv.index('--mode') + 1])
        sys.exit(0)

    shutil.rmtree('uninterrupted', ignore_errors = True)
    os.makedirs('uninterrupted')
    run_child('uninterrupted', 'uninterrupted')
    run_child('stopped', '.')
    run_child('resumed', '.')

    files_u = output_files('uninterrupted')
    files_r = output_files('.')
    assert files_u == files_r, 'The runs wrote different files: ' + str(sorted(files_u ^ files_r))
    exports = sorted(f for f in files_u if f.startswith('export_'))
    assert len(exports) == 4, exports
    differ = [f for f in sorted(files_u)
              if not filecmp.cmp(os.path.join('uninterrupted', f), f, shallow = False)]
    assert not differ, 'Files of the resumed run that differ from the uninterrupted run:\n' + '\n'.join(differ)
    for f in exports:
        assert section(f, 'compartments') == COMPARTMENTS, f + ': ' + str(section(f, 'compartments'))

    print('Passed: the resumed run wrote the uninterrupted run\'s 4 BNGL exports and ' +
          str(len(files_u) - 4) + ' count and visualization files.')
