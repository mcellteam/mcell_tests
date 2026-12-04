#!/usr/bin/env python3

# The warning of Model.schedule_checkpoint(iteration=N) called while iteration N runs: the
# checkpoint is saved at the start of iteration N + 1 instead. Model.save_checkpoint() called
# during an iteration also saves at the start of the next one, without a warning.
#
# Volume molecules A (1,000) in a 1 um box, A -> B; 30 iterations of 1 us. A reaction callback
# acts at the first reaction of:
# - iteration 10: it calls model.save_checkpoint(); saved at the start of iteration 11;
# - iteration 20: it calls model.schedule_checkpoint(iteration=20, continue_simulation=True);
#   saved at the start of iteration 21, with the warning.
# test_description.toml checks the warning, that it is the only one, and the iterations of the
# saves.

import sys
import os
import math

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TIME_STEP = 1e-6

model = m.Model()
model.config.time_step = TIME_STEP
model.config.seed = 1
model.config.total_iterations = 30
model.notifications.rxn_and_species_report = False

a = m.Species(name = 'A', diffusion_constant_3d = 1e-6)
b = m.Species(name = 'B', diffusion_constant_3d = 1e-6)
model.add_species(a)
model.add_species(b)
rxn_ab = m.ReactionRule(name = 'rxn_ab', reactants = [a.inst()], products = [b.inst()], fwd_rate = 2e4)
model.add_reaction_rule(rxn_ab)

box = m.geometry_utils.create_box('box', 1.0)
model.add_geometry_object(box)
model.add_release_site(m.ReleaseSite(name = 'rel_a', complex = a.inst(), region = box, number_to_release = 1000))

model.initialize()

acted = set()


def rxn_callback(rxn_info, context):
    it = int(math.floor(rxn_info.time / TIME_STEP + 1e-6))
    if it in acted:
        return
    if it == 10:
        acted.add(it)
        model.save_checkpoint()
    elif it == 20:
        acted.add(it)
        model.schedule_checkpoint(iteration = 20, continue_simulation = True)


model.register_reaction_callback(rxn_callback, None, rxn_ab)

model.run_iterations(model.config.total_iterations)
model.end_simulation()

assert acted == {10, 20}, 'The callback acted in iterations ' + str(sorted(acted))
