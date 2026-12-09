#!/usr/bin/env python3

# The use that Model.register_checkpoint_callback is for (requirement R2 of the checkpoint work):
# a function saves the context object of a reaction callback into each checkpoint, and a resumed
# run loads it and continues exactly as the uninterrupted run.
#
# Volume molecules only: 1000 A -> B in a closed 1 um box, 40 iterations of 1 us, seed 1. A
# reaction callback counts the reactions and sums the IDs of their reactants and products in
# its context, a dict. The checkpoint function writes the context and the CheckpointInfo into
# callback_context.json in the checkpoint's folder.
# The model runs twice, each in a child process:
# - 'uninterrupted', in the test's folder, with checkpoints at iterations 20 and 30;
# - 'resumed' from it_20, in the subfolder 'resumed', which starts with a copy of the count
#   files: the model this file builds loads the checkpoint, as the checkpoint's model.py does,
#   and the callback's context from callback_context.json; Model.initialize() asks again for the
#   checkpoint at 30, which it_20 saved as a request not saved yet.
# Each run writes the context at its end into final_context.json. The resumed run must write
# the same context, the same count files, and the same checkpoint it_30, byte for byte, its
# callback_context.json included.

import sys
import os
import math
import json
import shutil
import filecmp
import subprocess

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TIME_STEP = 1e-6
TOTAL = 40
RESUME_AT = 20
LATER = 30
CHECKPOINTS = os.path.join('checkpoints', 'seed_00001')
CONTEXT_FILE = 'callback_context.json'


def build_model():
    model = m.Model()
    model.config.time_step = TIME_STEP
    model.config.seed = 1
    model.config.total_iterations = TOTAL

    for n in 'AB':
        model.add_species(m.Species(name = n, diffusion_constant_3d = 1e-6))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_ab', reactants = [model.find_species('A').inst()],
        products = [model.find_species('B').inst()], fwd_rate = 1e5))

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_A', complex = model.find_species('A').inst(), region = box, number_to_release = 1000))
    for n in 'AB':
        model.add_count(m.Count(
            name = n, expression = m.CountTerm(species_pattern = model.find_species(n).inst()),
            every_n_timesteps = 1))
    return model


def rxn_callback(rxn_info, context):
    context['reactions'] += 1
    context['sum_of_ids'] += sum(rxn_info.reactant_ids) + sum(rxn_info.product_ids)
    context['last_iteration'] = int(math.floor(rxn_info.time / TIME_STEP + 1e-6))


def save_context(info, context):
    # context is the reaction callback's context
    with open(os.path.join(info.dir, CONTEXT_FILE), 'w') as f:
        json.dump({'context': context, 'iteration': info.iteration, 'time': info.time,
                   'triggers': [t.name for t in info.triggers]}, f, indent = 1, sort_keys = True)


def run_mode(mode, checkpoint_dir):
    model = build_model()
    if mode == 'resumed':
        # as the checkpoint's model.py does
        model.config.append_to_count_output_data = True
        model.load_checkpoint(checkpoint_dir)
        with open(os.path.join(checkpoint_dir, CONTEXT_FILE)) as f:
            saved = json.load(f)
        assert saved['iteration'] == RESUME_AT and saved['time'] == RESUME_AT * TIME_STEP, str(saved)
        context = saved['context']
    else:
        context = {'reactions': 0, 'sum_of_ids': 0, 'last_iteration': -1}
    model.initialize()

    model.register_reaction_callback(rxn_callback, context, model.find_reaction_rule('rxn_ab'))
    model.register_checkpoint_callback(save_context, context)
    if mode == 'uninterrupted':
        model.schedule_checkpoint(RESUME_AT, True)
        model.schedule_checkpoint(LATER, True)

    first_iteration = model.config.initial_iteration
    n = model.run_iterations(TOTAL - first_iteration)
    assert n == TOTAL - first_iteration, 'run_iterations simulated ' + str(n) + ' iterations'
    model.end_simulation()
    with open('final_context.json', 'w') as f:
        json.dump(context, f, indent = 1, sort_keys = True)


def run_child(args, cwd):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + cwd + ':\n' + res.stdout + res.stderr
    warnings = [l for l in res.stderr.splitlines() if l.startswith('warning: ')]
    assert not warnings, ' '.join(args) + ' printed warnings:\n' + '\n'.join(warnings)


def files_under(root, sub):
    res = set()
    for d, dirs, files in os.walk(os.path.join(root, sub)):
        dirs[:] = [x for x in dirs if x != '__pycache__']
        res.update(os.path.relpath(os.path.join(d, f), root) for f in files)
    return res


if __name__ == '__main__':
    if '--mode' in sys.argv:
        i = sys.argv.index('--mode')
        run_mode(sys.argv[i + 1], sys.argv[i + 2] if len(sys.argv) > i + 2 else None)
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    for d in ['checkpoints', 'react_data', 'resumed']:
        shutil.rmtree(d, ignore_errors = True)
    run_child([this_file, '--mode', 'uninterrupted'], '.')
    expected = ['it_' + str(RESUME_AT), 'it_' + str(LATER)]
    assert sorted(os.listdir(CHECKPOINTS)) == expected, 'Saved: ' + str(sorted(os.listdir(CHECKPOINTS)))
    with open(os.path.join(CHECKPOINTS, 'it_' + str(RESUME_AT), CONTEXT_FILE)) as f:
        saved = json.load(f)
    assert saved['triggers'] == ['SCHEDULE_CHECKPOINT'] and saved['context']['reactions'] > 0, str(saved)

    os.makedirs('resumed')
    shutil.copytree('react_data', os.path.join('resumed', 'react_data'))
    checkpoint_dir = os.path.abspath(os.path.join(CHECKPOINTS, 'it_' + str(RESUME_AT)))
    run_child([this_file, '--mode', 'resumed', checkpoint_dir], 'resumed')

    with open('final_context.json') as f:
        final_u = json.load(f)
    with open(os.path.join('resumed', 'final_context.json')) as f:
        final_r = json.load(f)
    assert final_u == final_r, \
        'The callback\'s context at the end: ' + str(final_u) + ' uninterrupted, ' + str(final_r) + ' resumed'
    assert final_r['reactions'] > saved['context']['reactions'], 'No reaction after the resume: ' + str(final_r)

    counts = files_under('.', 'react_data')
    assert counts == files_under('resumed', 'react_data'), 'The resumed run wrote other count files'
    later = files_under('.', os.path.join(CHECKPOINTS, 'it_' + str(LATER)))
    assert later == files_under('resumed', os.path.join(CHECKPOINTS, 'it_' + str(LATER))) and \
        os.path.join(CHECKPOINTS, 'it_' + str(LATER), CONTEXT_FILE) in later, \
        'The resumed run saved other files into it_' + str(LATER)
    differ = [f for f in sorted(counts | later)
              if not filecmp.cmp(f, os.path.join('resumed', f), shallow = False)]
    assert not differ, 'Files of the resumed run that differ from the uninterrupted run\'s:\n' + '\n'.join(differ)

    print('Passed: the run resumed at iteration ' + str(RESUME_AT) + ' with the callback\'s saved context ' +
          'counted ' + str(final_r['reactions']) + ' reactions as the uninterrupted run did, and wrote ' +
          str(len(counts | later)) + ' identical count and checkpoint files.')
