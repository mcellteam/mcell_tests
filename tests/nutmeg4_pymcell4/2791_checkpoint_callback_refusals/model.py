#!/usr/bin/env python3

# What a function registered with Model.register_checkpoint_callback, and another thread while it
# runs, may call. test_description.toml checks the messages, the saves, and that no warning was
# printed; this file asserts which folders the function was called for.
#
# Volume molecules only: 1000 A -> B in a closed 1 um box, 20 iterations of 1 us, seed 1.
# - The checkpoint of iteration 5, asked for before the run, is saved during
#   Model.run_iterations. From the function, Model.run_iterations, Model.end_simulation,
#   Model.save_checkpoint, Model.schedule_checkpoint for iteration 5 or an earlier one,
#   Model.initialize, Model.load_checkpoint and a rate change raise. Model.schedule_checkpoint
#   for iteration 12 and for iteration 0 (the start of iteration 6) are allowed. A thread that
#   the function starts and waits for gets the errors of Model.run_iterations and
#   Model.end_simulation, and its Model.save_checkpoint('from_thread_5') is saved with the
#   checkpoints of iteration 5, so the function is called for that folder too.
# - Between calls, after 10 iterations, Model.save_checkpoint() saves it_10 at once. From the
#   function, Model.schedule_checkpoint for iteration 10 raises; the thread it starts gets the
#   same errors as before, and its Model.save_checkpoint('from_thread_10') is saved at the start
#   of iteration 10, when Model.run_iterations is called again.

import sys
import os
import threading

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TIME_STEP = 1e-6
TOTAL = 20

model = m.Model()
model.config.time_step = TIME_STEP
model.config.seed = 1
model.config.total_iterations = TOTAL

for n in 'AB':
    model.add_species(m.Species(name = n, diffusion_constant_3d = 1e-6))
rxn = m.ReactionRule(
    name = 'rxn_ab', reactants = [model.find_species('A').inst()],
    products = [model.find_species('B').inst()], fwd_rate = 1e5)
model.add_reaction_rule(rxn)

box = m.geometry_utils.create_box('box', 1.0)
model.add_geometry_object(box)
model.add_release_site(m.ReleaseSite(
    name = 'rel_A', complex = model.find_species('A').inst(), region = box, number_to_release = 1000))
for n in 'AB':
    model.add_count(m.Count(
        name = n, expression = m.CountTerm(species_pattern = model.find_species(n).inst()),
        every_n_timesteps = 1))

model.initialize()


def attempt(where, function):
    try:
        function()
        print(where + ': no error', flush = True)
    except Exception as e:
        print(where + ': ' + type(e).__name__ + ': ' + str(e), flush = True)


def from_thread(where, custom_dir):
    def body():
        attempt(where, lambda: model.run_iterations(1))
        attempt(where, lambda: model.end_simulation())
        attempt(where, lambda: model.save_checkpoint(custom_dir))
    thread = threading.Thread(target = body)
    thread.start()
    thread.join()


calls = []

def checkpoint_function(info, context):
    calls.append((os.path.basename(info.dir), info.iteration, [t.name for t in info.triggers]))
    where = 'function in iteration ' + str(info.iteration)
    if os.path.basename(info.dir) == '.tmp_it_05':
        attempt(where, lambda: model.run_iterations(1))
        attempt(where, lambda: model.end_simulation())
        attempt(where, lambda: model.save_checkpoint())
        attempt(where, lambda: model.schedule_checkpoint(5, True))
        attempt(where, lambda: model.schedule_checkpoint(4, True))
        attempt(where, lambda: model.initialize())
        attempt(where, lambda: model.load_checkpoint(info.dir))
        attempt(where, lambda: setattr(rxn, 'fwd_rate', 2e5))
        attempt(where + ', iteration 12', lambda: model.schedule_checkpoint(12, True))
        attempt(where + ', iteration 0', lambda: model.schedule_checkpoint(0, True))
        from_thread('thread in iteration 5', 'from_thread_5')
    elif os.path.basename(info.dir) == '.tmp_it_10':
        attempt(where, lambda: model.schedule_checkpoint(10, True))
        from_thread('thread in iteration 10', 'from_thread_10')
        assert not os.path.exists('from_thread_10'), 'from_thread_10 was saved during the save of it_10'

model.register_checkpoint_callback(checkpoint_function, None)

model.schedule_checkpoint(5, True)
n = model.run_iterations(10)
assert n == 10, 'The first call of run_iterations simulated ' + str(n) + ' iterations'

model.save_checkpoint()
assert not os.path.exists('from_thread_10'), 'from_thread_10 was saved before the next call of run_iterations'

n = model.run_iterations(TOTAL - 10)
assert n == TOTAL - 10, 'The second call of run_iterations simulated ' + str(n) + ' iterations'
model.end_simulation()

expected = [
    ('.tmp_it_05', 5, ['SCHEDULE_CHECKPOINT']),
    ('.tmp_from_thread_5', 5, ['SAVE_CHECKPOINT']),
    ('.tmp_it_06', 6, ['SCHEDULE_CHECKPOINT']),
    ('.tmp_it_10', 10, ['SAVE_CHECKPOINT']),
    ('.tmp_from_thread_10', 10, ['SAVE_CHECKPOINT']),
    ('.tmp_it_12', 12, ['SCHEDULE_CHECKPOINT']),
]
assert calls == expected, 'The function was called for:\n' + '\n'.join(str(c) for c in calls)
print('Passed: the function was called for ' + str(len(calls)) + ' folders.', flush = True)
