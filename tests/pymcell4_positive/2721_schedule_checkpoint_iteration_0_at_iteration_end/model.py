#!/usr/bin/env python3

# Model.schedule_checkpoint(iteration = 0), and the signal SIGUSR1, ask for the start of the
# iteration after the current one. A request made during the last event of iteration K, after
# the simulation loop looked at its queue of requests for the last time in that iteration, must
# still be saved at the start of iteration K + 1, also when K is the run's last iteration.
#
# The last event of each iteration of a Python model is the Ctrl-C check, which takes the GIL.
# The model has no callbacks, so while Model.run_iterations runs, the simulation takes the GIL
# only there. The model runs FIRST_PART iterations. Then a second thread takes the GIL from the
# main thread at the start of the next Model.run_iterations call and keeps it while the
# simulation runs iteration FIRST_PART and waits for the GIL in its Ctrl-C check:
# - the main thread sets a short switch interval and, from C code with no Python bytecode in
#   between (call_from_c), opens the gate that the second thread waits at, adds up
#   GIL_HOLD_TERMS numbers, which keeps the GIL for a while, and calls Model.run_iterations;
# - the second thread, past the gate, waits for the GIL and, after one switch interval, asks the
#   main thread to drop it. The main thread runs C code and drops the GIL only in
#   Model.run_iterations; as the request is pending, CPython makes it wait there until the second
#   thread has taken the GIL (forced switching, Python/ceval_gil.c);
# - the second thread then, also from C code, adds up GIL_HOLD_TERMS numbers (meanwhile the
#   simulation runs iteration FIRST_PART and waits for the GIL; its own request to drop the GIL
#   is looked at only when this C code ends), reads the current iteration K from the count of
#   volume molecules Y (one is released at the start of each iteration, so there are K + 1
#   during iteration K) and asks for a checkpoint that continues the simulation:
#   - 'api': model.schedule_checkpoint(continue_simulation = True);
#   - 'signal': signal.pthread_kill(<this thread>, signal.SIGUSR1); MCell's own handler takes it
#     up in this thread before pthread_kill returns. (signal.raise_signal releases the GIL
#     around raise(), so the simulation could go on before the handler has run.)
# So the request is made in iteration FIRST_PART however fast the OS runs the second thread,
# also under full CPU load.
# 20 iterations. FIRST_PART 10: K is 10, and the checkpoint is saved at the start of iteration 11.
# FIRST_PART 19, the last iteration: at the start of iteration 20, by Model.end_simulation.
# No warning is printed. Each of the four cases runs in a child process, in its own subfolder.

import sys
import os
import shutil
import signal
import subprocess
import threading
import functools
import operator

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TIME_STEP = 1e-6
TOTAL = 20
GIL_HOLD_TERMS = 10**7  # about 0.1 s of adding up; one iteration of this model takes far less
CASES = [('api', 10), ('signal', 10), ('api', TOTAL - 1), ('signal', TOTAL - 1)]


def build_model():
    model = m.Model()
    model.config.time_step = TIME_STEP
    model.config.seed = 1
    model.config.total_iterations = TOTAL

    A = m.Species(name = 'A', diffusion_constant_3d = 1e-6)
    B = m.Species(name = 'B', diffusion_constant_3d = 1e-6)
    Y = m.Species(name = 'Y', diffusion_constant_3d = 1e-6)
    for s in [A, B, Y]:
        model.add_species(s)
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_ab', reactants = [A.inst()], products = [B.inst()], fwd_rate = 2e4))

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_A', complex = A.inst(), region = box, number_to_release = 1000))
    every_iteration = m.ReleasePattern(
        name = 'every_iteration', release_interval = TIME_STEP, train_duration = 1.0, train_interval = 2.0,
        number_of_trains = 1)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_Y', complex = Y.inst(), region = box, number_to_release = 1,
        release_pattern = every_iteration))

    counts = {}
    for s in [A, B, Y]:
        counts[s.name] = m.Count(
            name = s.name, expression = m.CountTerm(species_pattern = s.inst()),
            file_name = './react_data/seed_00001/' + s.name + '.dat', every_n_timesteps = 1)
        model.add_count(counts[s.name])
    return model, counts['Y']


def call_from_c(*functions):
    # calls the functions one after another from C code, with no Python bytecode in between, so
    # that the calling thread keeps the GIL from the first to the last; returns their results
    return list(map(operator.methodcaller('__call__'), functions))


def run_case(action, first_part):
    model, count_y = build_model()
    model.initialize()
    model.run_iterations(first_part)

    # a thread that waits this long for the GIL asks the thread that holds it to drop it
    sys.setswitchinterval(0.001)
    gate = threading.Lock()
    gate.acquire()
    result = {}
    def body():
        try:
            gate.acquire()
            # this thread now holds the GIL, which the main thread handed over in run_iterations
            if action == 'api':
                request = functools.partial(model.schedule_checkpoint, continue_simulation = True)
            else:
                request = functools.partial(signal.pthread_kill, threading.get_ident(), signal.SIGUSR1)
            values = call_from_c(
                functools.partial(sum, range(GIL_HOLD_TERMS)), count_y.get_current_value, request)
            # the simulation waited for the GIL in the Ctrl-C check of iteration first_part
            result['iteration'] = int(round(values[1])) - 1
        except Exception as e:
            result['error'] = repr(e)
    thread = threading.Thread(target = body)
    thread.start()
    call_from_c(
        gate.release, functools.partial(sum, range(GIL_HOLD_TERMS)),
        functools.partial(model.run_iterations, TOTAL - first_part))
    thread.join()
    model.end_simulation()
    assert 'error' not in result, 'The second thread failed: ' + result['error']
    assert result['iteration'] == first_part, \
        'The request was made in iteration ' + str(result['iteration']) + ' instead of ' + str(first_part)


if __name__ == '__main__':
    if '--case' in sys.argv:
        i = sys.argv.index('--case')
        run_case(sys.argv[i + 1], int(sys.argv[i + 2]))
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    for action, first_part in CASES:
        case_dir = action + '_' + str(first_part)
        shutil.rmtree(case_dir, ignore_errors = True)
        os.makedirs(case_dir)
        res = subprocess.run(
            [sys.executable, this_file, '--case', action, str(first_part)], cwd = case_dir,
            capture_output = True, text = True)
        output = res.stdout + res.stderr
        assert res.returncode == 0, case_dir + ' failed:\n' + output

        expected_it = first_part + 1
        expected_dir = os.path.join('checkpoints', 'seed_00001', 'it_' + str(expected_it))
        saving = [line for line in res.stdout.splitlines() if line.startswith('Saving scheduled checkpoint')]
        assert saving == ['Saving scheduled checkpoint in iteration ' + str(expected_it) + ' into ' +
                          expected_dir + os.sep], \
            case_dir + ': the request made in iteration ' + str(first_part) + ' saved ' + str(saving) + \
            ' instead of one checkpoint at the start of iteration ' + str(expected_it) + ':\n' + output
        saved = sorted(os.listdir(os.path.join(case_dir, 'checkpoints', 'seed_00001')))
        assert saved == ['it_' + str(expected_it)], case_dir + ': saved ' + str(saved)
        assert 'warning' not in res.stderr.lower(), case_dir + ' printed a warning:\n' + res.stderr
        if action == 'signal':
            assert 'User signal SIGUSR1 detected' in res.stdout, case_dir + ': no SIGUSR1 message:\n' + output

    print('Passed: in all ' + str(len(CASES)) + ' cases, the request made at the end of an iteration was ' +
          'saved at the start of the next one.')
