#!/usr/bin/env python3

# After Model.initialize(), the values of Config that initialize() copies into
# the simulation can't be changed: such a change would be ignored by the run
# but written into the next checkpoint. total_iterations is refused too: the
# names of the run's files have as many digits as the value that initialize()
# copies, and run_iterations refuses to run past it (decision 3A of 2026-12-18).
# The run-control values memory_limit_gb and continue_after_sigalrm stay
# settable, as do notifications and warnings. Replacing model.config is refused
# too.

import sys
import os

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

# a valid value for each value that initialize() copies into the simulation;
# setting any of them after initialize() is refused, whatever the value
REFUSED = {
    'seed': 2,
    'time_step': 2e-6,
    'use_bng_units': True,
    'surface_grid_density': 20000,
    'interaction_radius': 0.005,
    'intermembrane_interaction_radius': 0.005,
    'vacancy_search_distance': 10,
    'center_molecules_on_grid': True,
    'partition_dimension': 20,
    'initial_partition_origin': [-5, -5, -5],
    'subpartition_dimension': 0.5,
    'check_overlapped_walls': False,
    'reaction_class_cleanup_periodicity': 100,
    'species_cleanup_periodicity': 100,
    'molecules_order_random_shuffle_periodicity': 100,
    'sort_molecules': True,
    'initial_iteration': 0,
    'initial_time': 0,
    'initial_rng_state': m.RngState(
        randcnt = 0, aa = 0, bb = 0, cc = 0, randslr = [0] * 256, mm = [0] * 256, rngblocks = 0),
    'append_to_count_output_data': True,
    'total_iterations': 50
}

SETTABLE = {
    'memory_limit_gb': 100,
    'continue_after_sigalrm': True
}

a = m.Species('a', diffusion_constant_3d = 1e-6)

model = m.Model()
model.add_species(a)
model.add_release_site(m.ReleaseSite('rel_a', a, location = (0, 0, 0), number_to_release = 10))

# before initialize(), config can be changed
model.config.time_step = 1e-6

model.initialize()

for name, value in REFUSED.items():
    try:
        setattr(model.config, name, value)
    except RuntimeError as e:
        assert str(e) == "Value '" + name + "' of Config cannot be set after model is initialized.", str(e)
    else:
        assert False, 'Setting config.' + name + ' after initialize() was not refused.'

for name, value in SETTABLE.items():
    setattr(model.config, name, value)
    assert getattr(model.config, name) == value, name

try:
    model.config = m.Config()
except RuntimeError as e:
    assert str(e) == 'Value config of Model cannot be set after model is initialized.', str(e)
else:
    assert False, 'Replacing model.config after initialize() was not refused.'

model.notifications.rxn_and_species_report = False
model.warnings.high_reaction_probability = m.WarningLevel.IGNORE

model.run_iterations(2)
model.end_simulation()
print('Passed: config refuses changes after initialize(), total_iterations too, except for its run-control values.')
