#!/usr/bin/env python3

# Model.run_reaction with a reaction whose callback cancels it or raises an error: the reactant
# stays, there is no product, nothing is counted, and the simulation goes on.
#
# For a volume and a surface molecule, between two calls of Model.run_iterations and in the callback
# of another reaction. In a callback, the reactants of the reaction it was called for are refused.

import sys
import os

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TIME_STEP = 1e-6
NUM_TILES = 768 # on the membrane

model = m.Model()
model.config.time_step = TIME_STEP
model.config.seed = 1
model.config.total_iterations = 100
model.load_bngl('model.bngl')

rules = {name: model.find_reaction_rule(name) for name in ('a_to_b', 's_to_t', 'v_to_w')}
counts = {name: m.Count(name = name, expression = m.CountTerm(reaction_rule = rule)) for name, rule in rules.items()}
for count in counts.values():
    model.add_count(count)

model.initialize()


class CallbackError(Exception):
    pass


what = ''
num_run = 0     # reactions a_to_b, the same number of s_to_t
num_v_to_w = 0


def callback(rxn_info, context):
    if what == 'cancel':
        return True
    if what == 'raise an error':
        raise CallbackError()


def molecules():
    return {id: model.get_species_name(model.get_molecule(id).species_id) for id in model.get_molecule_ids()}


def check_run_reaction(rule_name, reactant, product, time):
    global what
    rule = rules[rule_name]
    expected = molecules()
    reactant_id = [id for id, name in expected.items() if name == reactant][0]

    what = 'cancel'
    assert model.run_reaction(rule, [reactant_id], time) == []
    assert molecules() == expected
    assert counts[rule_name].get_current_value() == num_run

    what = 'raise an error'
    try:
        model.run_reaction(rule, [reactant_id], time)
        assert False, "no error"
    except CallbackError:
        pass
    assert molecules() == expected
    assert counts[rule_name].get_current_value() == num_run

    what = 'go ahead'
    product_ids = model.run_reaction(rule, [reactant_id], time)
    assert len(product_ids) == 1
    del expected[reactant_id]
    expected[product_ids[0]] = product
    assert molecules() == expected
    assert counts[rule_name].get_current_value() == num_run + 1


def check_both(time):
    global num_run
    check_run_reaction('a_to_b', 'A@CP', 'B@CP', time)
    check_run_reaction('s_to_t', 'S@PM', 'T@PM', time)
    num_run += 1


def v_to_w_callback(rxn_info, context):
    global num_v_to_w
    num_v_to_w += 1
    if num_v_to_w > 10:
        return
    check_both(rxn_info.time)

    try:
        model.run_reaction(rules['v_to_w'], rxn_info.reactant_ids, rxn_info.time)
        assert False, "no error"
    except RuntimeError as e:
        assert "is a reactant of the reaction whose callback is running" in str(e), str(e)


model.register_reaction_callback(callback, None, rules['a_to_b'])
model.register_reaction_callback(callback, None, rules['s_to_t'])
model.register_reaction_callback(v_to_w_callback, None, rules['v_to_w'])

# the seed species are released in the first iteration
model.run_iterations(1)
check_both(1 * TIME_STEP)
check_both(1 * TIME_STEP)
model.run_iterations(9)
check_both(10 * TIME_STEP)
model.run_iterations(10)
assert num_v_to_w > 10 and num_run == 13

names = list(molecules().values())
for name, number in {
        'A@CP': 20 - num_run, 'B@CP': num_run, 'S@PM': 20 - num_run, 'T@PM': num_run,
        'V@CP': 50 - num_v_to_w, 'W@CP': num_v_to_w}.items():
    assert names.count(name) == number, "%d %s instead of %d" % (names.count(name), name, number)
assert len(names) == 90
assert counts['v_to_w'].get_current_value() == num_v_to_w

# all tiles of the membrane without a molecule are free
model.release_molecules(m.ReleaseSite(
    name = 'fill', complex = m.Complex('S', orientation = m.Orientation.UP), region = model.find_geometry_object('CP'),
    number_to_release = NUM_TILES - 20, release_time = 20 * TIME_STEP))
assert len(model.get_molecule_ids()) == 90 + NUM_TILES - 20

model.end_simulation()
