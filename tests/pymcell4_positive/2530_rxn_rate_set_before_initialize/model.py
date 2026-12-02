#!/usr/bin/env python3

# Sets ReactionRule.fwd_rate and ReactionRule.rev_rate before Model.initialize()
# and checks that the simulation uses the new rates.
#
# ReactionRule::is_initialized() tests the pointer ReactionRule::world, which
# used to be left uninitialized until Model.initialize(). When that memory was
# not zero, set_fwd_rate() before initialize() took the path for an initialized
# model and crashed in update_reaction_rate(). This was seen when a checkpoint's
# model.py was resumed with a rate set before initialize(). Whether it crashed
# depended on memory contents, so this test checks the behavior and cannot
# force the old crash.

import sys
import os

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

NUM = 100
SLOW = 1e-3  # with a time step of 1 us, no reaction is expected in 2 iterations
FAST = 1e9   # every molecule reacts in the first iteration

a = m.Species('a', diffusion_constant_3d = 1e-6)
b = m.Species('b', diffusion_constant_3d = 1e-6)
c = m.Species('c', diffusion_constant_3d = 1e-6)
d = m.Species('d', diffusion_constant_3d = 1e-6)

a_to_b = m.ReactionRule(
    name = 'a_to_b', reactants = [a.inst()], products = [b.inst()], fwd_rate = SLOW)

c_d = m.ReactionRule(
    name = 'c_to_d', reactants = [c.inst()], products = [d.inst()], fwd_rate = SLOW,
    rev_name = 'd_to_c', rev_rate = SLOW)

model = m.Model()
for s in [a, b, c, d]:
    model.add_species(s)
model.add_reaction_rule(a_to_b)
model.add_reaction_rule(c_d)
model.add_release_site(m.ReleaseSite('rel_a', a, location = (0, 0, 0), number_to_release = NUM))
model.add_release_site(m.ReleaseSite('rel_d', d, location = (0, 0, 0), number_to_release = NUM))

# the rates under test, set before initialize()
a_to_b.fwd_rate = FAST
c_d.rev_rate = FAST

model.initialize()
model.run_iterations(2)

counts = {s.name: len(model.get_molecule_ids(pattern = s)) for s in [a, b, c, d]}
print(counts)
assert counts == {'a': 0, 'b': NUM, 'c': NUM, 'd': 0}, \
    "Rates set before initialize() were not used: " + str(counts)

model.end_simulation()
