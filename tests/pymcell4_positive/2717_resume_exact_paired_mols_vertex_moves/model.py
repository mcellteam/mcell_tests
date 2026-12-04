#!/usr/bin/env python3

# A resume from a checkpoint keeps the pairs of surface molecules that Model.pair_molecules made:
# a vertex move after the resume also moves the walls that the pairs bind, as in the
# uninterrupted run.
#
# Surface molecules a and b, which don't diffuse, on wall 0 of the 0.2 um boxes 'box1' and
# 'box2', paired after their release at iteration 0; volume molecules v in both boxes, v -> w.
# 12 iterations of 1 us. From iteration 4 on, after each iteration, the vertices of wall 0 of
# box1 move by (-0.02, -0.02, 0) um, and through the pair the vertices of wall 0 of box2, which
# holds b, move with them. Counts and ASCII visualization every iteration.
#
# The model runs three times, each in a child process:
# - 'uninterrupted', in a subfolder, with checkpoints at iterations 4 and 8 that continue;
# - 'stopped', in the test's folder, which stops at its checkpoint of iteration 4;
# - 'resumed', in the test's folder, which loads that checkpoint into the model this file builds,
#   as the checkpoint's own model.py does, and then moves vertices as 'uninterrupted' does.
# Both runs write the pairs and the vertices of box2 after each vertex move to
# vertex_data/box2.txt. The resumed run must give the uninterrupted run's count files,
# visualization files, checkpoints and vertex_data, byte for byte. The tester also compares its
# count files and last frame with ref_react_data_4 and ref_viz_data_4.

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

FIRST = 4   # 'stopped' stops at its checkpoint of this iteration, vertices move from it on
LATER = 8   # a checkpoint of both runs after the resume
TOTAL = 12  # iterations
VERTEX_DATA = os.path.join('vertex_data', 'box2.txt')


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = TOTAL
    model.config.partition_dimension = 2
    model.config.subpartition_dimension = 0.5

    a = m.Species(name = 'a', diffusion_constant_2d = 0)
    b = m.Species(name = 'b', diffusion_constant_2d = 0)
    v = m.Species(name = 'v', diffusion_constant_3d = 1e-6)
    w = m.Species(name = 'w', diffusion_constant_3d = 1e-6)
    for s in [a, b, v, w]:
        model.add_species(s)
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_vw', reactants = [v.inst()], products = [w.inst()], fwd_rate = 1e4))

    box1 = m.geometry_utils.create_box('box1', 0.2)
    sr1 = m.SurfaceRegion(name = 'sr1', wall_indices = [0])
    box1.surface_regions = [sr1]
    model.add_geometry_object(box1)

    box2 = m.geometry_utils.create_box('box2', 0.2)
    sr2 = m.SurfaceRegion(name = 'sr2', wall_indices = [0])
    box2.surface_regions = [sr2]
    box2.translate((0.5, 0, 0))
    model.add_geometry_object(box2)

    # in this order, a gets ID 0 and b ID 1
    model.add_release_site(m.ReleaseSite(name = 'rel_a', complex = a, region = sr1, number_to_release = 1))
    model.add_release_site(m.ReleaseSite(name = 'rel_b', complex = b, region = sr2, number_to_release = 1))
    model.add_release_site(m.ReleaseSite(name = 'rel_v1', complex = v, region = box1, number_to_release = 50))
    model.add_release_site(m.ReleaseSite(name = 'rel_v2', complex = v, region = box2, number_to_release = 50))

    for s in [v, w]:
        model.add_count(m.Count(
            name = s.name, expression = m.CountTerm(species_pattern = s.inst()),
            file_name = './react_data/seed_00001/' + s.name + '.dat', every_n_timesteps = 1))

    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './viz_data/seed_00001/Scene', every_n_timesteps = 1))
    return model


def move_vertices_and_run(model):
    # from iteration FIRST on, as the resume starts there
    box1 = model.find_geometry_object('box1')
    box2 = model.find_geometry_object('box2')
    os.makedirs(os.path.dirname(VERTEX_DATA), exist_ok = True)
    with open(VERTEX_DATA, 'w') as f:
        for it in range(FIRST, TOTAL):
            model.run_iterations(1)
            for i in range(3):
                model.add_vertex_move(box1, box1.wall_list[0][i], (-0.02, -0.02, 0))
            model.apply_vertex_moves()
            vertices = [model.get_vertex(box2, i) for i in range(len(box2.vertex_list))]
            f.write(str(it + 1) + ' | ' + repr(model.get_paired_molecules()) + ' | ' +
                    repr([[v[0], v[1], v[2]] for v in vertices]) + '\n')


def run_mode(mode, checkpoint_dir):
    model = build_model()
    if mode == 'resumed':
        # as the checkpoint's model.py does
        model.config.append_to_count_output_data = True
        model.load_checkpoint(checkpoint_dir)
        model.initialize()
        model.schedule_checkpoint(iteration = LATER, continue_simulation = True)
        move_vertices_and_run(model)
        model.end_simulation()
        return

    model.initialize()
    model.run_iterations(1)  # releases a, b and v
    assert model.get_species_name(model.get_molecule(0).species_id) == 'a'
    assert model.get_species_name(model.get_molecule(1).species_id) == 'b'
    model.pair_molecules(0, 1)

    model.schedule_checkpoint(iteration = FIRST, continue_simulation = (mode == 'uninterrupted'))
    model.schedule_checkpoint(iteration = LATER, continue_simulation = True)
    model.run_iterations(FIRST - 1)
    if mode == 'uninterrupted':
        move_vertices_and_run(model)
    else:
        model.run_iterations(1)  # saves the checkpoint and stops
    model.end_simulation()


def run_child(args, cwd):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + cwd + ':\n' + res.stdout + res.stderr


def output_files(root):
    # count, visualization and checkpoint files and the vertices, without the bytecode Python
    # writes on import
    res = set()
    for sub in ['react_data', 'viz_data', 'checkpoints', 'vertex_data']:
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
        i = sys.argv.index('--mode')
        run_mode(sys.argv[i + 1], sys.argv[i + 2] if len(sys.argv) > i + 2 else None)
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    for d in ['uninterrupted', 'vertex_data']:
        shutil.rmtree(d, ignore_errors = True)
    os.makedirs('uninterrupted')
    run_child([this_file, '--mode', 'uninterrupted'], 'uninterrupted')
    run_child([this_file, '--mode', 'stopped'], '.')

    checkpoint_dir = m.run_utils.get_last_checkpoint_dir(1)
    assert checkpoint_dir, 'The stopped run saved no checkpoint'
    run_child([this_file, '--mode', 'resumed', os.path.abspath(checkpoint_dir)], '.')

    # the uninterrupted run kept its pair, which moved box2
    with open(os.path.join('uninterrupted', VERTEX_DATA)) as f:
        lines = [line.split(' | ') for line in f.read().splitlines()]
    assert all(line[1] == '{0: 1, 1: 0}' for line in lines), 'The uninterrupted run lost its pair'
    assert lines[0][2] != lines[-1][2], 'The vertex moves did not move box2'

    n = compare_with_uninterrupted('uninterrupted')
    print('Passed: the resumed run wrote the uninterrupted run\'s ' + str(n) +
          ' count, visualization, checkpoint and vertex files.')
