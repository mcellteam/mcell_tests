#!/usr/bin/env python3

# Model.schedule_checkpoint from another thread puts the request into the scheduler's queue of
# requests, which the simulation thread empties while Model.run_iterations runs. Both lock the
# queue's mutex; a request must never fail because the other thread holds it (it raised
# "RuntimeError: Resource deadlock avoided" when the two threads shared one std::unique_lock).
#
# Volume molecules A (1,000) -> B in a 1 um box, 20,000 iterations of 1 us, no counts. While
# Model.run_iterations runs, a second thread asks again and again, up to MAX_REQUESTS times, for
# a checkpoint at an iteration after the run's last, which is never saved. Neither thread may
# fail, and Model.run_iterations must simulate all iterations.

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

TOTAL = 20000
MAX_REQUESTS = 20000

model = m.Model()
model.config.time_step = 1e-6
model.config.seed = 1
model.config.total_iterations = TOTAL
model.notifications.iteration_report = False

A = m.Species(name = 'A', diffusion_constant_3d = 1e-6)
B = m.Species(name = 'B', diffusion_constant_3d = 1e-6)
model.add_species(A)
model.add_species(B)
model.add_reaction_rule(m.ReactionRule(
    name = 'rxn_ab', reactants = [A.inst()], products = [B.inst()], fwd_rate = 2e4))
box = m.geometry_utils.create_box('box', 1.0)
model.add_geometry_object(box)
model.add_release_site(m.ReleaseSite(
    name = 'rel_A', complex = A.inst(), region = box, number_to_release = 1000))
model.initialize()

stop = threading.Event()
result = {'requests': 0}


def body():
    try:
        while not stop.is_set() and result['requests'] < MAX_REQUESTS:
            model.schedule_checkpoint(iteration = TOTAL + 1, continue_simulation = True)
            result['requests'] += 1
    except Exception as e:
        result['error'] = repr(e)


thread = threading.Thread(target = body)
thread.start()
try:
    n = model.run_iterations(TOTAL)
finally:
    stop.set()
    thread.join()
assert 'error' not in result, \
    'Request ' + str(result['requests'] + 1) + ' of the second thread failed: ' + result['error']
assert n == TOTAL, 'run_iterations simulated ' + str(n) + ' iterations instead of ' + str(TOTAL)
model.end_simulation()

print('Passed: the second thread made ' + str(result['requests']) + ' requests while the simulation ran.')
