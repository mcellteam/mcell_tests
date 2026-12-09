#!/usr/bin/env python3

# The warnings of a resume through the checkpoint's own model.py, run as a script from a folder
# that holds a customization.py; test_description.toml checks them:
# - customization.py defines custom_config, which is not run on a resume;
# - it defines custom_init_and_run but not custom_resume_and_run, so the simulation resumes
#   without custom_init_and_run;
# - MCell: when the resumed model first runs iterations or saves a checkpoint, it has fewer
#   functions registered with Model.register_reaction_callback, register_mol_wall_hit_callback
#   or register_checkpoint_callback than the model that saved the checkpoint; one line for each
#   kind, once.
#
# Volume molecules only: 100 A -> B in a closed 1 um box, 10 iterations of 1 us, seed 1. The
# original run, in the subfolder 'original', registers a reaction callback, two mol-wall-hit
# callbacks (for A and for B on the box) and a checkpoint callback, and stops at its checkpoint
# of iteration 5. Each case runs
# that checkpoint's model.py in a copy of 'original', from the copy, with its own customization.py:
# - 'plain': none;
# - 'config_and_init': custom_config and custom_init_and_run, which raise if called;
# - 'some_again': custom_resume_and_run, which registers the reaction callback and one of the
#   mol-wall-hit callbacks again, and calls Model.save_checkpoint() before
#   Model.run_iterations(); the warnings come from save_checkpoint();
# - 'all_again': custom_resume_and_run, which registers all callbacks again and calls
#   Model.save_checkpoint(), and custom_save_checkpoint, which the checkpoint's model.py
#   registers and the save calls; no warning.
# This file checks that each case ran to the end and called the hooks it should, and the order
# of the output of 'some_again'. It writes the output of the cases into its own.

import sys
import os
import shutil
import subprocess

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

CHECKPOINT = os.path.join('checkpoints', 'seed_00001', 'it_05')

# the parts of the cases' customization.py files
CALLBACKS = '''
import sys


def rxn_callback(info, context):
    pass


def wall_hit_callback(info, context):
    pass


def register_callbacks(model, num_wall_hit_callbacks):
    model.register_reaction_callback(rxn_callback, None, model.find_reaction_rule('rxn_ab'))
    for n in 'AB'[:num_wall_hit_callbacks]:
        model.register_mol_wall_hit_callback(
            wall_hit_callback, None, model.find_geometry_object('box'), model.find_species(n))
'''

CASES = {
    'plain': None,
    'config_and_init': '''
def custom_config(model):
    raise RuntimeError('custom_config was called')


def custom_init_and_run(model):
    raise RuntimeError('custom_init_and_run was called')
''',
    'some_again': CALLBACKS + '''

def custom_resume_and_run(model, checkpoint_dir):
    print('custom_resume_and_run called')
    model.initialize()
    register_callbacks(model, 1)
    print('save_checkpoint starts', file = sys.stderr, flush = True)
    model.save_checkpoint('saved_after_resume')
    print('save_checkpoint returned', file = sys.stderr, flush = True)
    model.run_iterations(model.config.total_iterations - model.config.initial_iteration)
    model.end_simulation()
''',
    'all_again': CALLBACKS + '''

def custom_save_checkpoint(model, info):
    print('custom_save_checkpoint called for iteration ' + str(info.iteration))


def custom_resume_and_run(model, checkpoint_dir):
    print('custom_resume_and_run called')
    model.initialize()
    register_callbacks(model, 2)
    model.save_checkpoint('saved_after_resume')
    model.run_iterations(model.config.total_iterations - model.config.initial_iteration)
    model.end_simulation()
''',
}


def run_original():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = 10

    for n in 'AB':
        model.add_species(m.Species(name = n, diffusion_constant_3d = 1e-6))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_ab', reactants = [model.find_species('A').inst()],
        products = [model.find_species('B').inst()], fwd_rate = 1e5))
    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_A', complex = model.find_species('A').inst(), region = box, number_to_release = 100))
    model.initialize()

    def callback(info, context):
        pass
    model.register_reaction_callback(callback, None, model.find_reaction_rule('rxn_ab'))
    for n in 'AB':
        model.register_mol_wall_hit_callback(callback, None, box, model.find_species(n))
    model.register_checkpoint_callback(callback, None)

    model.schedule_checkpoint(5, False)
    n = model.run_iterations(10)
    assert n == 5, 'The original run stopped after ' + str(n) + ' iterations'
    model.end_simulation()


def run(args, cwd):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    sys.stdout.write(res.stdout)
    sys.stderr.write(res.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + cwd
    return res


if __name__ == '__main__':
    if '--original' in sys.argv:
        run_original()
        sys.exit(0)

    shutil.rmtree('original', ignore_errors = True)
    os.makedirs('original')
    run([os.path.abspath(__file__), '--original'], 'original')
    assert os.path.isfile(os.path.join('original', CHECKPOINT, 'simulation_state.bin'))

    for case, text in CASES.items():
        shutil.rmtree(case, ignore_errors = True)
        shutil.copytree('original', case)
        if text is not None:
            with open(os.path.join(case, 'customization.py'), 'w') as f:
                f.write(text)
        print('Case ' + case + ':')
        res = run([os.path.abspath(os.path.join(case, CHECKPOINT, 'model.py'))], case)
        out = res.stdout.splitlines()
        assert 'Iteration 10, simulation finished successfully' in out, case + ' did not run to the end'
        calls = out.count('custom_resume_and_run called')
        assert calls == (1 if case in ['some_again', 'all_again'] else 0), \
            case + ' called custom_resume_and_run ' + str(calls) + ' times'
        if case in ['some_again', 'all_again']:
            assert os.path.isfile(os.path.join(case, 'saved_after_resume', 'simulation_state.bin')), case
        if case == 'all_again':
            assert out.count('custom_save_checkpoint called for iteration 5') == 1, \
                'custom_save_checkpoint was not called for saved_after_resume'
        if case == 'some_again':
            err = res.stderr.splitlines()
            start, end = err.index('save_checkpoint starts'), err.index('save_checkpoint returned')
            warnings = [i for i, l in enumerate(err) if l.startswith('warning: ')]
            assert len(warnings) == 2 and all(start < i < end for i in warnings), \
                'The warnings of some_again were not printed by save_checkpoint:\n' + res.stderr

    print('Passed: the cases resumed to the end and called the expected hooks.')
