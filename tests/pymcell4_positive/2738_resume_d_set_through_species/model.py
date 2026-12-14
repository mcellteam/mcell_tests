#!/usr/bin/env python3

# On a resume, a diffusion constant set through a species' molecule type reaches the simulation
# the same way as one set through Model.find_elementary_molecule_type (decision 3A of 2026-12-14,
# TODO §13.18). A checkpoint writes the molecule types with their values and the species by name,
# so each resumed species used to hold a molecule type of its own, without values, beside the
# model's type of the same name; a value set on it made Model.initialize() raise ValueError.
# Model.load_checkpoint now points each such molecule type at the model's.
#
# Volume and surface molecules in a closed 1 um box: 50 volume molecules of the simple species A
# and 30 surface molecules of the simple species S, 10 iterations of 1 us, seed 1; a count of each
# species, and ASCII visualization, every iteration.
#
# The model runs in child processes:
# - 'uninterrupted', in a subfolder, with checkpoints at iterations 5 and 8 that continue;
# - 'stopped', in a subfolder, which stops at its checkpoint of iteration 5.
# Each case then runs that checkpoint's model.py in a copy of 'stopped', from the copy:
# - 'species': customization.py's custom_resume_and_run sets the diffusion constants of A and S to
#   0 through model.find_species(...).elementary_molecules[0].elementary_molecule_type;
# - 'find': the same through model.find_elementary_molecule_type(...);
# - 'none': no customization.py.
# 'species' and 'find' must give the same count, visualization and checkpoint files, in which no
# molecule moves after iteration 5; 'none' must give the uninterrupted run's files, byte for byte.

import sys
import os
import re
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

FIRST = 5  # 'stopped' stops at its checkpoint of this iteration
LATER = 8  # a checkpoint of the runs after the resume
CHECKPOINT = os.path.join('checkpoints', 'seed_00001', 'it_05')

RESUME = '''
def custom_resume_and_run(model, checkpoint_dir):
    {a}.diffusion_constant_3d = 0
    {s}.diffusion_constant_2d = 0
    model.initialize()
    model.run_iterations(model.config.total_iterations - model.config.initial_iteration)
    model.end_simulation()
'''

CASES = {
    'species': RESUME.format(
        a = "model.find_species('A').elementary_molecules[0].elementary_molecule_type",
        s = "model.find_species('S').elementary_molecules[0].elementary_molecule_type"),
    'find': RESUME.format(
        a = "model.find_elementary_molecule_type('A')",
        s = "model.find_elementary_molecule_type('S')"),
    'none': None,
}


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = 10
    model.config.partition_dimension = 2

    sp_a = m.Species(name = 'A', diffusion_constant_3d = 1e-6)
    sp_s = m.Species(name = 'S', diffusion_constant_2d = 1e-7)
    model.add_species(sp_a)
    model.add_species(sp_s)

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_a', complex = sp_a, region = box, number_to_release = 50))
    model.add_release_site(m.ReleaseSite(
        name = 'rel_s', complex = sp_s.inst(orientation = m.Orientation.UP), region = box,
        number_to_release = 30))

    for s in [sp_a, sp_s]:
        model.add_count(m.Count(
            name = 'c' + s.name, expression = m.CountTerm(species_pattern = s.inst()),
            file_name = './react_data/seed_00001/' + s.name + '.dat', every_n_timesteps = 1))
    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './viz_data/seed_00001/Scene', every_n_timesteps = 1))
    return model


def run_mode(mode):
    model = build_model()
    model.initialize()
    model.schedule_checkpoint(iteration = FIRST, continue_simulation = (mode == 'uninterrupted'))
    model.schedule_checkpoint(iteration = LATER, continue_simulation = True)
    model.run_iterations(model.config.total_iterations)
    model.end_simulation()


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


def compare_runs(dir_1, dir_2):
    files_1 = output_files(dir_1)
    files_2 = output_files(dir_2)
    assert files_1 == files_2, \
        'The runs wrote different files.\nOnly ' + dir_1 + ': ' + str(sorted(files_1 - files_2)) + \
        '\nOnly ' + dir_2 + ': ' + str(sorted(files_2 - files_1))
    differ = [f for f in sorted(files_1)
              if not filecmp.cmp(os.path.join(dir_1, f), os.path.join(dir_2, f), shallow = False)]
    assert not differ, 'Files of ' + dir_2 + ' that differ from ' + dir_1 + ':\n' + '\n'.join(differ)
    return len(files_1)


def check_nothing_moves_after(case, iteration):
    viz_dir = os.path.join(case, 'viz_data', 'seed_00001')
    frames = {}
    for f in os.listdir(viz_dir):
        match = re.match(r'^Scene\.ascii\.(\d+)\.dat$', f)
        if match and int(match.group(1)) >= iteration:
            with open(os.path.join(viz_dir, f)) as fin:
                frames[int(match.group(1))] = fin.read()
    assert sorted(frames) == list(range(iteration, 11)), case + ': frames ' + str(sorted(frames))
    assert frames[iteration].count('\n') == 80, case + ': expected 80 molecules in frame ' + str(iteration)
    moved = [i for i in sorted(frames) if frames[i] != frames[iteration]]
    assert not moved, case + ': molecules moved after iteration ' + str(iteration) + ', in frames ' + str(moved)


if __name__ == '__main__':
    if '--mode' in sys.argv:
        run_mode(sys.argv[sys.argv.index('--mode') + 1])
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    for mode in ['uninterrupted', 'stopped']:
        shutil.rmtree(mode, ignore_errors = True)
        os.makedirs(mode)
        run_child([this_file, '--mode', mode], mode)
    assert os.path.isfile(os.path.join('stopped', CHECKPOINT, 'simulation_state.bin'))

    for case, text in CASES.items():
        shutil.rmtree(case, ignore_errors = True)
        shutil.copytree('stopped', case)
        if text is not None:
            with open(os.path.join(case, 'customization.py'), 'w') as f:
                f.write(text)
        run_child([os.path.abspath(os.path.join(case, CHECKPOINT, 'model.py'))], case)

    n = compare_runs('uninterrupted', 'none')
    check_nothing_moves_after('find', FIRST)
    n_d0 = compare_runs('find', 'species')
    print('Passed: the resume without changes wrote the uninterrupted run\'s ' + str(n) + ' files, and the ' +
          'diffusion constants set through the species gave the ' + str(n_d0) + ' files of those set ' +
          'through find_elementary_molecule_type, with no molecule moving after the resume.')
