#!/usr/bin/env python3

# A checkpoint of a model with species that have no name, or a compartment set apart from the
# name, resumes through its own model.py exactly like the uninterrupted run (decisions 2A and 3A
# of 2026-12-14, TODO §13.17). The checkpoint writes a species without a name under its BNGL
# string, which used to be written as name = 'unset', so that all such species shared the
# variable species_unset; and it writes compartment_name when it is set, which it used to drop,
# so that a release into the species' compartment stopped the resume.
#
# Volume and surface molecules in a closed 1 um box CP that is a BNGL compartment:
# - A, volume molecules without a name and with compartment_name 'CP', released into CP;
#   A decays;
# - S, surface molecules without a name, released on the box;
# - C(b!1).D(c!1), a volume complex without a name, released at the center;
# - E, volume molecules named E with compartment_name 'CP', released into CP;
# - F, volume molecules without a name, made by Complex.as_species(), released in the box.
# 10 iterations of 1 us; a count of each species, and CellBlender and ASCII visualization,
# every iteration.
#
# The model runs three times, each in a child process:
# - 'uninterrupted', in a subfolder, with checkpoints at iterations 5 and 8 that continue;
# - 'stopped', in the test's folder, which stops at its checkpoint of iteration 5;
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

FIRST = 5  # 'stopped' stops at its checkpoint of this iteration
LATER = 8  # a checkpoint of both runs after the resume


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = 10
    model.config.partition_dimension = 2

    A = m.ElementaryMoleculeType('A', diffusion_constant_3d = 1e-6)
    S = m.ElementaryMoleculeType('S', diffusion_constant_2d = 1e-7)
    ct_b = m.ComponentType('b')
    ct_c = m.ComponentType('c')
    C = m.ElementaryMoleculeType('C', components = [ct_b], diffusion_constant_3d = 1e-6)
    D = m.ElementaryMoleculeType('D', components = [ct_c], diffusion_constant_3d = 1e-6)
    E = m.ElementaryMoleculeType('E', diffusion_constant_3d = 1e-6)
    F = m.ElementaryMoleculeType('F', diffusion_constant_3d = 1e-6)
    for t in [A, S, C, D, E, F]:
        model.add_elementary_molecule_type(t)

    sp_a = m.Species(elementary_molecules = [A.inst()], compartment_name = 'CP')
    sp_s = m.Species(elementary_molecules = [S.inst()])
    sp_cd = m.Species(elementary_molecules = [
        C.inst(components = [ct_b.inst(bond = 1)]), D.inst(components = [ct_c.inst(bond = 1)])])
    sp_e = m.Species(name = 'E', compartment_name = 'CP')
    sp_f = m.Complex(elementary_molecules = [F.inst()]).as_species()
    species = [sp_a, sp_s, sp_cd, sp_e, sp_f]
    for s in species:
        model.add_species(s)

    model.add_reaction_rule(m.ReactionRule(
        name = 'a_decay', reactants = [sp_a.inst()], products = [], fwd_rate = 3e4))

    box = m.geometry_utils.create_box('CP', 1.0)
    box.is_bngl_compartment = True
    model.add_geometry_object(box)
    model.add_release_site(m.ReleaseSite(name = 'rel_a', complex = sp_a, number_to_release = 50))
    model.add_release_site(m.ReleaseSite(
        name = 'rel_s', complex = sp_s.inst(orientation = m.Orientation.UP), region = box,
        number_to_release = 30))
    model.add_release_site(m.ReleaseSite(
        name = 'rel_cd', complex = sp_cd, shape = m.Shape.SPHERICAL, location = (0, 0, 0),
        site_diameter = 0, number_to_release = 20))
    model.add_release_site(m.ReleaseSite(name = 'rel_e', complex = sp_e, number_to_release = 40))
    model.add_release_site(m.ReleaseSite(
        name = 'rel_f', complex = sp_f, region = box, number_to_release = 25))

    for name, s in zip(['A', 'S', 'CD', 'E', 'F'], species):
        model.add_count(m.Count(
            name = 'c' + name, expression = m.CountTerm(species_pattern = s),
            file_name = './react_data/seed_00001/' + name + '.dat', every_n_timesteps = 1))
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
