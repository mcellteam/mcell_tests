#!/usr/bin/env python3

# A resume from a checkpoint continues exactly like the uninterrupted run: volume and surface
# molecules, with molecule-order shuffles before the checkpoint (the order and the second
# generator, aux_rng, are saved), defunct molecules still in the simulation order, a counted
# volume, and a reaction count that carries over.
#
# Volume molecules A (1,000), B, X and C in a closed 1 um box 'box' with a transparent 0.4 um box
# 'inner' inside: A -> B + X, X -> 0 within about 10 ns, B + B -> C. Surface molecules S (300, on
# 'box'): S -> T, and B + S -> S. Shuffles every 5 iterations; 60 iterations of 1 us.
#
# The model runs three times, each in a child process:
# - 'uninterrupted', in a subfolder, with checkpoints at iterations 33 and 50 that continue;
# - 'stopped', in the test's folder, which stops at its checkpoint of iteration 33;
# - the checkpoint's own model.py, which resumes 'stopped' in the test's folder.
# The resumed run must give the uninterrupted run's count files, visualization files (molecule IDs
# and positions) and checkpoints, byte for byte. The tester also compares its count files and last
# frame with ref_react_data_4 and ref_viz_data_4.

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

FIRST = 33  # 'stopped' stops at its checkpoint of this iteration
LATER = 50  # a checkpoint of both runs after the resume


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = 60
    model.config.molecules_order_random_shuffle_periodicity = 5

    sp = {n: m.Species(name = n, diffusion_constant_3d = 1e-6) for n in 'ABXC'}
    sp['S'] = m.Species(name = 'S', diffusion_constant_2d = 1e-7)
    sp['T'] = m.Species(name = 'T', diffusion_constant_2d = 1e-7)
    for s in sp.values():
        model.add_species(s)

    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_abx', reactants = [sp['A'].inst()], products = [sp['B'].inst(), sp['X'].inst()],
        fwd_rate = 2e4))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_x', reactants = [sp['X'].inst()], products = [], fwd_rate = 1e8))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_bb', reactants = [sp['B'].inst(), sp['B'].inst()], products = [sp['C'].inst()],
        fwd_rate = 1e9))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_st', reactants = [sp['S'].inst()], products = [sp['T'].inst()], fwd_rate = 1e3))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_bs',
        reactants = [sp['B'].inst(orientation = m.Orientation.UP), sp['S'].inst(orientation = m.Orientation.UP)],
        products = [sp['S'].inst(orientation = m.Orientation.UP)], fwd_rate = 1e9))

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    transp = m.SurfaceClass(
        name = 'transp', type = m.SurfacePropertyType.TRANSPARENT, affected_complex_pattern = m.AllMolecules)
    model.add_surface_class(transp)
    inner = m.geometry_utils.create_box('inner', 0.4)
    inner.surface_class = transp
    model.add_geometry_object(inner)

    model.add_release_site(m.ReleaseSite(
        name = 'rel_A', complex = sp['A'].inst(), region = box - inner, number_to_release = 1000))
    model.add_release_site(m.ReleaseSite(
        name = 'rel_S', complex = sp['S'].inst(orientation = m.Orientation.UP), region = box,
        number_to_release = 300))

    def count(name, term):
        model.add_count(m.Count(
            name = name, expression = term, file_name = './react_data/seed_00001/' + name + '.dat',
            every_n_timesteps = 1))
    for n in ['A', 'B', 'X', 'C', 'S', 'T']:
        count(n, m.CountTerm(species_pattern = sp[n].inst()))
    count('B_inner', m.CountTerm(species_pattern = sp['B'].inst(), region = inner))
    count('rxn_abx', m.CountTerm(reaction_rule = model.find_reaction_rule('rxn_abx')))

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
