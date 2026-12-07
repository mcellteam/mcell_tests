#!/usr/bin/env python3

# An error raised by a function registered with Model.register_checkpoint_callback: MCell warns
# that the checkpoint was not saved, and the error passes unchanged to Model.run_iterations,
# Model.save_checkpoint or Model.end_simulation, whichever was saving. The files written so far
# stay in the temporary folder .tmp_<name>, and the next save into the same folder deletes it.
# test_description.toml checks the warnings word for word and what this file prints; this file
# asserts the folders.
#
# Volume molecules only: 1000 A -> B in a closed 1 um box, 10 iterations of 1 us, seed 1.
# Asked for before the run: checkpoints into 'ckpt' and into it_03 at iteration 3, into 'ckpt'
# at iteration 6, and into it_10 at iteration 10. The function writes a file and raises
# CheckpointFunctionError for .tmp_ckpt at iteration 3, for .tmp_ckpt2 and for .tmp_it_10:
# - Model.run_iterations(10) raises it at the start of iteration 3; it_03, asked for the same
#   iteration and not saved yet, is dropped with it;
# - Model.save_checkpoint('ckpt2') between calls raises it;
# - Model.run_iterations(7) simulates iterations 3 to 9 and saves 'ckpt' at iteration 6, which
#   deletes .tmp_ckpt first;
# - Model.end_simulation() raises it while saving it_10; a second call ends the simulation.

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
TOTAL = 10
CHECKPOINTS = os.path.join('checkpoints', 'seed_00001')
MCELL_FILES = {'geometry.py', 'instantiation.py', 'model.py', 'observables.py', 'simulation_state.bin',
               'subsystem.py'}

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

model.initialize()


class CheckpointFunctionError(Exception):
    pass


calls = []

def checkpoint_function(info, context):
    calls.append((info.dir, info.iteration))
    with open(os.path.join(info.dir, 'own.txt'), 'w') as f:
        f.write('written by the function\n')
    if (os.path.basename(info.dir), info.iteration) in context:
        raise CheckpointFunctionError('raised for ' + info.dir)

model.register_checkpoint_callback(
    checkpoint_function, {('.tmp_ckpt', 3), ('.tmp_ckpt2', 3), ('.tmp_it_10', 10)})


def files(folder):
    return set(os.listdir(folder)) if os.path.isdir(folder) else None


def check_kept(tmp, final):
    assert files(tmp) == MCELL_FILES | {'own.txt'}, tmp + ' holds ' + str(files(tmp))
    assert not os.path.exists(final), final + ' exists'


model.schedule_checkpoint(3, True, 'ckpt')
model.schedule_checkpoint(3, True)
model.schedule_checkpoint(6, True, 'ckpt')
model.schedule_checkpoint(10, True)

try:
    model.run_iterations(TOTAL)
    assert False, 'run_iterations did not raise'
except CheckpointFunctionError as e:
    print('run_iterations raised CheckpointFunctionError: ' + str(e), flush = True)
check_kept('.tmp_ckpt', 'ckpt')
assert not os.path.exists(CHECKPOINTS), 'Saved: ' + str(files(CHECKPOINTS))

try:
    model.save_checkpoint('ckpt2')
    assert False, 'save_checkpoint did not raise'
except CheckpointFunctionError as e:
    print('save_checkpoint raised CheckpointFunctionError: ' + str(e), flush = True)
check_kept('.tmp_ckpt2', 'ckpt2')

n = model.run_iterations(TOTAL - 3)
assert n == TOTAL - 3, 'The second call of run_iterations simulated ' + str(n) + ' iterations'
assert files('ckpt') == MCELL_FILES | {'own.txt'}, 'ckpt holds ' + str(files('ckpt'))
assert not os.path.exists('.tmp_ckpt'), '.tmp_ckpt was not deleted'

try:
    model.end_simulation()
    assert False, 'end_simulation did not raise'
except CheckpointFunctionError as e:
    print('end_simulation raised CheckpointFunctionError: ' + str(e), flush = True)
check_kept(os.path.join(CHECKPOINTS, '.tmp_it_10'), os.path.join(CHECKPOINTS, 'it_10'))
model.end_simulation()

expected = [('.tmp_ckpt', 3), ('.tmp_ckpt2', 3), ('.tmp_ckpt', 6), (os.path.join(CHECKPOINTS, '.tmp_it_10'), 10)]
assert calls == expected, 'The function was called for ' + str(calls)
with open(os.path.join('react_data', 'seed_00001', 'B.dat')) as f:
    times = [float(l.split()[0]) for l in f]
# one row for each iteration, 0 to TOTAL: the simulation went through all of them
assert [round(t / TIME_STEP) for t in times] == list(range(TOTAL + 1)), 'B.dat has the times ' + str(times)
print('Passed: three errors of the function, each with its folder kept, and the simulation ended.', flush = True)
