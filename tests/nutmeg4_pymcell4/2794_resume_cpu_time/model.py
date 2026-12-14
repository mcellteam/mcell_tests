#!/usr/bin/env python3

# The CPU time lines that Model.end_simulation() prints (decision 1B of 2026-12-14, TODO §13.15):
# - "Initialization CPU time", from the start of the process to the end of Model.initialize(),
#   which on a resume includes Model.load_checkpoint() and the restore of the molecules;
# - "Simulation CPU time", from the end of Model.initialize() to the end of the run;
# - "Simulation CPU time without iteration 0", from the start of iteration 1, printed only
#   when the run ran iteration 1 from its start; a resume from a checkpoint saved after
#   iteration 1 used to print a value read from an uninitialized variable here.
#
# Volume molecules only: 100 A -> B in a closed 1 um box, 10 iterations of 1 us, seed 1. The
# original run, in the subfolder 'original', saves a checkpoint at iteration 1, continues, and
# stops at its checkpoint of iteration 5. Each checkpoint's model.py then runs in a copy of
# 'original', from the copy: the resume from iteration 1 stops at iteration 5 again, because the
# checkpoint keeps the original's request for it, and the resume from iteration 5 runs to
# iteration 10.
# This file checks the lines of each run: their order, which of them it prints, and that no
# value is negative. It writes the output of the runs into its own, where
# test_description.toml counts the lines.

import sys
import os
import re
import shutil
import subprocess

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

INIT = 'Initialization CPU time = '
SIM = 'Simulation CPU time = '
WITHOUT_IT0 = 'Simulation CPU time without iteration 0 = '
VALUES = re.compile(r'^(\S+) \(user\) and (\S+) \(system\)$')


def run_original():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = 10

    for n in 'AB':
        model.add_species(m.Species(name = n, diffusion_constant_3d = 1e-6))
    model.add_reaction_rule(m.ReactionRule(
        name = 'rxn_ab', reactants = [model.find_species('A').inst()],
        products = [model.find_species('B').inst()], fwd_rate = 1e5))
    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    model.add_release_site(m.ReleaseSite(
        name = 'rel_A', complex = model.find_species('A').inst(), region = box, number_to_release = 100))
    model.initialize()

    model.schedule_checkpoint(1, True)
    model.schedule_checkpoint(5, False)
    n = model.run_iterations(10)
    assert n == 5, 'The original run stopped after ' + str(n) + ' iterations'
    model.end_simulation()


def run(args, cwd):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    sys.stdout.write(res.stdout)
    sys.stderr.write(res.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + cwd
    return res


def values(line, prefix):
    match = VALUES.match(line[len(prefix):])
    assert match, 'Unexpected line: ' + line
    user, system = float(match.group(1)), float(match.group(2))
    assert user >= 0 and system >= 0, 'Negative value: ' + line
    return user, system


def check_cpu_time_lines(name, stdout, expect_without_it0):
    lines = stdout.splitlines()
    i_init = [i for i, l in enumerate(lines) if l.startswith(INIT)]
    i_sim = [i for i, l in enumerate(lines) if l.startswith(SIM)]
    i_without = [i for i, l in enumerate(lines) if l.startswith(WITHOUT_IT0)]
    assert len(i_init) == 1 and len(i_sim) == 1, name + ': expected one line of each:\n' + stdout
    assert i_sim[0] == i_init[0] + 1, name + ': the simulation line does not follow the initialization line'
    values(lines[i_init[0]], INIT)
    sim = values(lines[i_sim[0]], SIM)
    if expect_without_it0:
        assert i_without == [i_sim[0] + 1], name + ': expected the line without iteration 0 after the simulation line'
        without_it0 = values(lines[i_without[0]], WITHOUT_IT0)
        # iteration 1 starts after the end of initialize()
        assert without_it0[0] <= sim[0] and without_it0[1] <= sim[1], \
            name + ': the time without iteration 0 is longer than the simulation time'
    else:
        assert not i_without, name + ': unexpected line ' + lines[i_without[0]]


if __name__ == '__main__':
    if '--original' in sys.argv:
        run_original()
        sys.exit(0)

    shutil.rmtree('original', ignore_errors = True)
    os.makedirs('original')
    res = run([os.path.abspath(__file__), '--original'], 'original')
    check_cpu_time_lines('original', res.stdout, True)

    for it, expect_without_it0, last_line in [
            ('it_01', True, 'Iteration 5, simulation finished successfully, terminated with a checkpoint'),
            ('it_05', False, 'Iteration 10, simulation finished successfully')]:
        checkpoint = os.path.join('checkpoints', 'seed_00001', it)
        assert os.path.isfile(os.path.join('original', checkpoint, 'simulation_state.bin')), it
        case = 'resume_' + it
        shutil.rmtree(case, ignore_errors = True)
        shutil.copytree('original', case)
        print('Resume from ' + it + ':')
        res = run([os.path.abspath(os.path.join(case, checkpoint, 'model.py'))], case)
        assert last_line in res.stdout.splitlines(), case + ' did not run to its end'
        check_cpu_time_lines(case, res.stdout, expect_without_it0)

    print('Passed: each run printed its CPU time lines in order, with values that are not negative.')
