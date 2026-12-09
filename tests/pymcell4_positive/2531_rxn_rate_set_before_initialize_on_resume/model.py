#!/usr/bin/env python3

# Checks the warning printed by Model.initialize() of a model resumed from a
# checkpoint of the older format, through Model.checkpointed_molecules, when
# ReactionRule.fwd_rate or rev_rate of a unimolecular reaction was set before
# initialize(): molecules restored from such a checkpoint keep the reaction
# times drawn with the previous rate. A checkpoint that Model.load_checkpoint()
# loads applies the rates set before initialize() to the restored molecules, so
# its resume prints no warning.
#
# The original run saves a checkpoint; each case then runs in a child process
# that builds the model and loads the checkpoint the way the checkpoint's
# model.py does, up to initialize(), and the warnings it prints are checked. The case older_format
# builds the model with molecules given as m.ChkptVolMol, as a checkpoint of the
# older format does (test 2700's stored checkpoint).

import sys
import os
import subprocess

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

RATE = 1e4      # mean lifetime 100 iterations with a time step of 1 us
NEW_RATE = 1e5
SAVE_ITERATION = 10

WARN_FWD = 'fwd_rate of ReactionRule a_to_b was set before Model.initialize() of a model resumed from a checkpoint.'
WARN_REV = 'rev_rate of ReactionRule c_to_d was set before Model.initialize() of a model resumed from a checkpoint.'
ANY_WARNING = 'was set before Model.initialize() of a model resumed from a checkpoint.'


def build_model():
    species = {n: m.Species(n, diffusion_constant_3d = 1e-6) for n in ['a', 'b', 'c', 'd', 'e', 'f', 'g']}
    model = m.Model()
    for s in species.values():
        model.add_species(s)

    # unimolecular, its fwd_rate is changed
    model.add_reaction_rule(m.ReactionRule(
        name = 'a_to_b', reactants = [species['a'].inst()], products = [species['b'].inst()],
        fwd_rate = RATE))
    # reversible, both directions unimolecular, its rev_rate is changed
    model.add_reaction_rule(m.ReactionRule(
        name = 'c_to_d', reactants = [species['c'].inst()], products = [species['d'].inst()],
        fwd_rate = RATE, rev_name = 'd_to_c', rev_rate = RATE))
    # bimolecular, its probabilities are computed by initialize(), so no warning
    model.add_reaction_rule(m.ReactionRule(
        name = 'e_f', reactants = [species['e'].inst(), species['f'].inst()], products = [species['g'].inst()],
        fwd_rate = 1e8))

    for n, num in [('a', 1000), ('d', 200), ('e', 50), ('f', 50)]:
        model.add_release_site(m.ReleaseSite(
            'rel_' + n, species[n], location = (0, 0, 0), number_to_release = num))
    return model


def child(case):
    if case == 'fresh':
        model = build_model()
    elif case == 'older_format':
        # a resume of the older format at iteration 10, with 20 molecules a, the
        # reactant of a_to_b, and 20 molecules d, the reactant of d_to_c
        model = build_model()
        model.config.initial_iteration = SAVE_ITERATION
        model.config.initial_time = SAVE_ITERATION * 1e-6
        mols = []
        for i in range(40):
            mols.append(m.ChkptVolMol(
                id = i, species = model.find_species('a' if i < 20 else 'd'),
                diffusion_time = SAVE_ITERATION * 1e-6, birthday = 0, flags = 2,
                pos = m.Vec3(0.001 * i, 0, 0)))
        model.checkpointed_molecules = mols
    else:
        # build the model as the checkpoint's model.py does, up to its resume section, and load
        # the checkpoint as that section does before initialize()
        sys.path.insert(0, os.getcwd())
        with open('model.py') as f:
            head, sep, _ = f.read().partition('\n# ---- resume simulation ----\n')
        assert sep, 'The resume section was not found in the checkpoint model.py'
        g = {'__name__': 'checkpoint_model', '__file__': os.path.abspath('model.py')}
        exec(head, g)
        model = g['model']
        model.load_checkpoint(os.path.dirname(os.path.abspath('model.py')))

    a_to_b = model.find_reaction_rule('a_to_b')
    c_to_d = model.find_reaction_rule('c_to_d')
    e_f = model.find_reaction_rule('e_f')

    if case in ['before', 'fresh', 'older_format']:
        a_to_b.fwd_rate = NEW_RATE
        c_to_d.rev_rate = NEW_RATE
        e_f.fwd_rate = 2e8
    elif case == 'same':
        a_to_b.fwd_rate = RATE

    model.initialize()

    if case == 'after':
        a_to_b.fwd_rate = NEW_RATE
        c_to_d.rev_rate = NEW_RATE

    model.run_iterations(1)
    model.end_simulation()


def run_child(case, cwd):
    res = subprocess.run(
        [sys.executable, os.path.abspath(__file__), '--child', case],
        cwd = cwd, capture_output = True, text = True)
    out = res.stdout + res.stderr
    assert res.returncode == 0, 'Case ' + case + ' failed:\n' + out
    return out


if __name__ == '__main__':
    if '--child' in sys.argv:
        child(sys.argv[sys.argv.index('--child') + 1])
        sys.exit(0)

    model = build_model()
    model.initialize()
    model.run_iterations(SAVE_ITERATION)
    model.save_checkpoint()
    model.end_simulation()

    checkpoint_dir = m.run_utils.get_last_checkpoint_dir(1)
    assert checkpoint_dir, 'The checkpoint was not saved'

    out = run_child('older_format', '.')
    print(out)
    assert WARN_FWD in out, 'Missing warning for fwd_rate:\n' + out
    assert WARN_REV in out, 'Missing warning for rev_rate:\n' + out
    assert out.count(ANY_WARNING) == 2, 'Unexpected warning for the bimolecular rule:\n' + out

    for case, cwd in [('before', checkpoint_dir), ('same', checkpoint_dir), ('after', checkpoint_dir), ('fresh', '.')]:
        out = run_child(case, cwd)
        assert ANY_WARNING not in out, 'Unexpected warning in case ' + case + ':\n' + out

    print('Passed: warnings only for unimolecular rates changed before initialize() of a model '
          'resumed from a checkpoint of the older format.')
