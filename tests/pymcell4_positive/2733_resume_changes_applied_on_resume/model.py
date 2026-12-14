#!/usr/bin/env python3

# Changes made to a resumed model between Model.load_checkpoint() and Model.initialize() that an
# uninterrupted run cannot make at the checkpoint's iteration T, so test 2732 cannot compare them
# with one: each case checks what the change must do from T on (decisions 6A, 7A, 8B, 9A, 10B, 11A
# and 16A of 2026-12-08, and 2A of 2026-12-14).
#
# Volume and surface molecules, closed 1 um box, 20 iterations of 1 us, T = 10:
# - volume: a -> b at 1e4 /s (300 a); p parked, with D = 0 and no reactions (50); w with D = 0
#   waiting for w -> b at 1e4 /s (50); e + f -> g at 1e8 /M/s (50 each); v -> b with the rate
#   table 1e4 /s, then 1e6 /s from 15 us (100 v); b and g diffuse;
# - surface: sa -> sb at 1e4 /s (100 sa); sp0 parked, with D = 0 and no reactions (30).
# Counts of a, b, p, w, g, v, sa, sb and sp0, and an ASCII viz output of b every 5 iterations.
#
# 'stopped' stops at its checkpoint of iteration T. Each case resumes a copy of it in a child
# process with build_model(), Model.load_checkpoint(), the case's change, initialize(), for some
# cases a step after initialize(), and run_iterations() to the end, and checks the molecules or
# the files. The parent checks each child's exit code and, for some cases, what the child printed.
# The case 'none' gives the counts and the printouts that some cases compare with.
#
# A custom time step or space step set on a resume cannot show here: the counts of every iteration
# are barriers, which cut a longer step at the next iteration. Test 2739 has those cases.

import sys
import os
import shutil
import signal
import subprocess
import threading
import time

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TOTAL = 20
SAVED = 10  # T
CHECKPOINT = os.path.join('checkpoints', 'seed_00001', 'it_' + str(SAVED))
REACT_DATA = os.path.join('react_data', 'seed_00001')
VIZ_B = os.path.join('viz_data_b', 'seed_00001')


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = TOTAL

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    sp = {}
    for n, D in [('a', 1e-6), ('b', 1e-6), ('p', 0), ('w', 0), ('e', 1e-6), ('f', 1e-6), ('g', 1e-6),
                 ('v', 1e-6)]:
        sp[n] = m.Species(name = n, diffusion_constant_3d = D)
    for n, D in [('sa', 1e-7), ('sb', 1e-7), ('sp0', 0)]:
        sp[n] = m.Species(name = n, diffusion_constant_2d = D)
    for s in sp.values():
        model.add_species(s)

    def rule(name, reactants, products, **rate):
        model.add_reaction_rule(m.ReactionRule(
            name = name, reactants = reactants, products = products, **rate))
    up = m.Orientation.UP
    rule('a_to_b', [sp['a'].inst()], [sp['b'].inst()], fwd_rate = 1e4)
    rule('w_to_b', [sp['w'].inst()], [sp['b'].inst()], fwd_rate = 1e4)
    rule('e_f', [sp['e'].inst(), sp['f'].inst()], [sp['g'].inst()], fwd_rate = 1e8)
    rule('v_to_b', [sp['v'].inst()], [sp['b'].inst()], variable_rate = [[0, 1e4], [15e-6, 1e6]])
    rule('sa_to_sb', [sp['sa'].inst(orientation = up)], [sp['sb'].inst(orientation = up)], fwd_rate = 1e4)

    for n, number in [('a', 300), ('p', 50), ('w', 50), ('e', 50), ('f', 50), ('v', 100)]:
        model.add_release_site(m.ReleaseSite(
            name = 'rel_' + n, complex = sp[n].inst(), region = box, number_to_release = number))
    for n, number in [('sa', 100), ('sp0', 30)]:
        model.add_release_site(m.ReleaseSite(
            name = 'rel_' + n, complex = sp[n].inst(orientation = up), region = box, number_to_release = number))

    for n in ['a', 'b', 'p', 'w', 'g', 'v', 'sa', 'sb', 'sp0']:
        model.add_count(count(sp[n], n))
    # the case 'changed_viz_output' changes its species
    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './' + VIZ_B + '/Scene', species_list = [sp['b']],
        every_n_timesteps = 5))
    return model


def count(species, name, file_name = None):
    return m.Count(name = name, expression = m.CountTerm(species_pattern = species.inst()),
                   file_name = file_name or './' + REACT_DATA + '/' + name + '.dat')


def run_stopped():
    model = build_model()
    model.initialize()
    model.schedule_checkpoint(iteration = SAVED, continue_simulation = False)
    model.run_iterations(TOTAL)
    model.end_simulation()


# ---- the cases' changes, made between load_checkpoint() and initialize() ----

def new_species_c(model):
    c = m.Species(name = 'c', diffusion_constant_3d = 1e-6)
    model.add_species(c)
    model.add_count(count(c, 'c'))
    return c


def change(model, case):
    sp = model.find_species
    rule = model.find_reaction_rule
    # build_model() defines simple species, whose molecule types the model lists only from
    # initialize() on; the checkpoint's subsystem.py lists them
    def mol_type(name):
        return sp(name).elementary_molecules[0].elementary_molecule_type
    box = model.find_geometry_object('box')
    if case == 'none':
        pass
    # D through ElementaryMoleculeType (16A), for molecules that were parked or waiting at the save
    elif case == 'D_parked_volume':
        mol_type('p').diffusion_constant_3d = 1e-6
    elif case == 'D_waiting_volume':
        mol_type('w').diffusion_constant_3d = 1e-6
    elif case == 'D_parked_surface':
        mol_type('sp0').diffusion_constant_2d = 1e-7
    elif case == 'D_zero':
        mol_type('b').diffusion_constant_3d = 0
    # new rules after the checkpoint's (9A)
    elif case == 'new_rule_parked':
        model.add_reaction_rule(m.ReactionRule(
            name = 'p_to_b', reactants = [sp('p').inst()], products = [sp('b').inst()], fwd_rate = 1e5))
    elif case == 'new_rule_diffusing':
        model.add_reaction_rule(m.ReactionRule(
            name = 'b_to_g', reactants = [sp('b').inst()], products = [sp('g').inst()], fwd_rate = 1e5))
    # new and changed objects, converted after the restore (10B)
    elif case == 'new_species':
        c = new_species_c(model)
        model.add_reaction_rule(m.ReactionRule(
            name = 'b_to_c', reactants = [sp('b').inst()], products = [c.inst()], fwd_rate = 1e5))
    elif case == 'new_release_site':
        c = new_species_c(model)
        model.add_release_site(m.ReleaseSite(
            name = 'rel_c', complex = c.inst(), region = box, number_to_release = 40, release_time = 12e-6))
    elif case == 'new_release_site_before_T':
        model.add_release_site(m.ReleaseSite(
            name = 'rel_p2', complex = sp('p').inst(), region = box, number_to_release = 40, release_time = 0))
    elif case == 'changed_release_site':
        c = new_species_c(model)
        rs = [r for r in model.release_sites if r.name == 'rel_p'][0]
        rs.complex = c.inst()
        rs.release_time = 12e-6
    elif case == 'new_viz_output':
        model.add_viz_output(m.VizOutput(
            mode = m.VizMode.ASCII, output_files_prefix = './viz_data/seed_00001/Scene', every_n_timesteps = 5))
    elif case == 'new_count':
        model.add_count(count(sp('e'), 'e'))
    elif case == 'new_count_existing_file':
        with open(os.path.join(REACT_DATA, 'e.dat'), 'w') as f:
            f.write('rows of an earlier resume\n')
        model.add_count(count(sp('e'), 'e'))
    # rate tables (8B)
    elif case == 'table_later_entry':
        rule('a_to_b').variable_rate = [[0, 1e4], [15e-6, 1e6]]
    elif case == 'table_to_fixed_rate':
        rule('v_to_b').fwd_rate = 1e4
    # partition sizes (6A) and the other physics fields of config (7A)
    elif case == 'partition_sizes':
        model.config.partition_dimension = 3.0
        model.config.subpartition_dimension = 0.25
        model.config.initial_partition_origin = [-1.5, -1.5, -1.5]
    elif case == 'other_config_fields':
        c = model.config
        c.interaction_radius = 0.01
        c.intermembrane_interaction_radius = 0.01
        c.use_bng_units = True
        c.vacancy_search_distance = 0.05
        c.center_molecules_on_grid = True
        c.check_overlapped_walls = False
        c.sort_molecules = True
        c.reaction_class_cleanup_periodicity = 3
        c.species_cleanup_periodicity = 4
        c.molecules_order_random_shuffle_periodicity = 5
        c.append_to_count_output_data = False
    # a checkpoint's viz output that names new species (2A of 2026-12-14): volume c made from b,
    # surface sc made from sa
    elif case == 'changed_viz_output':
        c = new_species_c(model)
        sc = m.Species(name = 'sc', diffusion_constant_2d = 1e-7)
        model.add_species(sc)
        up = m.Orientation.UP
        model.add_reaction_rule(m.ReactionRule(
            name = 'b_to_c', reactants = [sp('b').inst()], products = [c.inst()], fwd_rate = 1e5))
        model.add_reaction_rule(m.ReactionRule(
            name = 'sa_to_sc', reactants = [sp('sa').inst(orientation = up)],
            products = [sc.inst(orientation = up)], fwd_rate = 1e5))
        model.viz_outputs[0].species_list = [sp('b'), c, sc]
    # notifications and warnings (2A of 2026-12-14); 1000 e and 1000 f released at T react at
    # 2e9 /M/s, with a probability of about 0.74, which the warning of high_reaction_probability
    # reports at the end
    elif case == 'notifications_and_warnings':
        model.notifications.rxn_and_species_report = True
        model.notifications.iteration_report = False
        model.notifications.rxn_probability_changed = False
        model.warnings.high_reaction_probability = m.WarningLevel.WARNING
        rule('e_f').fwd_rate = 2e9
        for n in ['e', 'f']:
            model.add_release_site(m.ReleaseSite(
                name = 'rel_' + n + '_at_T', complex = sp(n).inst(), region = box, number_to_release = 1000,
                release_time = SAVED * 1e-6))
    # run control (2A of 2026-12-14): total_iterations sets the iteration report's total and the
    # width of the checkpoints' folder names; continue_after_sigalrm lets the run go on after the
    # checkpoint that a SIGALRM asks for
    elif case == 'run_control':
        model.config.total_iterations = 100
        model.config.continue_after_sigalrm = True
    elif case == 'memory_limit':
        model.config.memory_limit_gb = 0
    elif case == 'release_molecules_after_initialize':
        pass  # after_initialize()
    else:
        assert False, case


# ---- the steps of some cases after initialize() and the molecules of T ----

def after_initialize(model, case):
    if case == 'run_control':
        # the signal handler sets a flag, which the run's first step finds; it schedules the
        # checkpoint at the start of the next iteration, T + 1
        signal.pthread_kill(threading.get_ident(), signal.SIGALRM)
    elif case == 'release_molecules_after_initialize':
        # volume molecules p and surface molecules sp0, which neither react nor diffuse
        box = model.find_geometry_object('box')
        for n, number, orientation in [('p', 20, m.Orientation.DEFAULT), ('sp0', 10, m.Orientation.UP)]:
            model.release_molecules(m.ReleaseSite(
                name = 'rel_' + n + '_after_initialize', complex = model.find_species(n).inst(orientation = orientation),
                region = box, number_to_release = number, release_time = SAVED * 1e-6))


# ---- the checks, in the child after the run ----

# the molecules of each species with their positions
def molecules(model):
    res = {}
    for i in model.get_molecule_ids():
        mol = model.get_molecule(i)
        res[i] = (model.get_species_name(mol.species_id), tuple(mol.pos3d))
    return res


# of the molecules of a species at T that are still there at the end: how many moved, of how many
def moved(start, end, species):
    ids = [i for i, (s, pos) in start.items() if s == species and i in end]
    return sum(1 for i in ids if end[i][1] != start[i][1]), len(ids)


def rows(name):
    with open(os.path.join(REACT_DATA, name + '.dat')) as f:
        return [line.split() for line in f.read().splitlines()]


def value(name, time):
    return [int(r[1]) for r in rows(name) if abs(float(r[0]) - time) < 1e-9][0]


def check_case(case, start, end):
    if case in ['D_parked_volume', 'D_waiting_volume', 'D_parked_surface']:
        species = {'D_parked_volume': 'p', 'D_waiting_volume': 'w', 'D_parked_surface': 'sp0'}[case]
        n_moved, n = moved(start, end, species)
        assert n > 0 and n_moved == n, species + ': ' + str(n_moved) + ' of ' + str(n) + ' moved'
    elif case == 'none':
        # parked molecules stay where they are
        for species in ['p', 'w', 'sp0']:
            n_moved, n = moved(start, end, species)
            assert n > 0 and n_moved == 0, species + ': ' + str(n_moved) + ' of ' + str(n) + ' moved'
        assert not any(os.path.exists(os.path.join('reports', n + '_report_00001.txt')) for n in ['rxn', 'species'])
    elif case == 'D_zero':
        n_moved, n = moved(start, end, 'b')
        assert n > 0 and n_moved == 0, 'b: ' + str(n_moved) + ' of ' + str(n) + ' moved'
    elif case == 'new_rule_parked':
        assert 0 < value('p', 20e-6) < value('p', 10e-6) == 50, rows('p')
    elif case == 'new_rule_diffusing':
        b_at_T = [i for i, (s, pos) in start.items() if s == 'b']
        assert b_at_T and sum(1 for i in b_at_T if i not in end) > 0, 'no b of T reacted'
    elif case == 'new_species':
        c = rows('c')
        assert is_at(c[0][0], SAVED) and int(c[-1][1]) > 0, c
    elif case == 'new_release_site':
        assert value('c', 11e-6) == 0 and value('c', 12e-6) == 40 and is_at(rows('c')[0][0], SAVED), rows('c')
    elif case == 'new_release_site_before_T':
        assert all(int(r[1]) == 50 for r in rows('p')), rows('p')
    elif case == 'changed_release_site':
        # the checkpoint's p stay, rel_p now releases c at 12 us
        assert all(int(r[1]) == 50 for r in rows('p')), rows('p')
        assert value('c', 11e-6) == 0 and value('c', 12e-6) == 50, rows('c')
    elif case == 'new_viz_output':
        frames = sorted(os.listdir(os.path.join('viz_data', 'seed_00001')))
        assert frames == ['Scene.ascii.10.dat', 'Scene.ascii.15.dat', 'Scene.ascii.20.dat'], frames
    elif case in ['new_count', 'new_count_existing_file']:
        e = rows('e')
        assert is_at(e[0][0], SAVED) and len(e) == TOTAL - SAVED + 1, e
    elif case in ['partition_sizes', 'other_config_fields']:
        # all molecules of T that cannot react are there at the end, and the counts go on to the end
        for species in ['p', 'sp0']:
            assert moved(start, end, species)[1] == {'p': 50, 'sp0': 30}[species]
        assert is_at(rows('a')[-1][0], TOTAL), rows('a')[-1]
    elif case in ['table_later_entry', 'table_to_fixed_rate']:
        pass  # compared with the case 'none' by the parent
    elif case == 'changed_viz_output':
        # the frames before T list b only, those after T b, c and sc
        assert viz_species(5) == {'b'} and viz_species(15) == viz_species(20) == {'b', 'c', 'sc'}, \
            [viz_species(i) for i in [5, 15, 20]]
    elif case == 'notifications_and_warnings':
        # the parent checks the printouts
        assert all(os.path.isfile(os.path.join('reports', n + '_report_00001.txt')) for n in ['rxn', 'species'])
    elif case == 'run_control':
        dirs = sorted(os.listdir(os.path.join('checkpoints', 'seed_00001')))
        assert dirs == ['it_011', 'it_10'], dirs
        assert is_at(rows('a')[-1][0], TOTAL), rows('a')[-1]
    elif case == 'memory_limit':
        pass  # the parent checks that the memory limit ended the run
    elif case == 'release_molecules_after_initialize':
        new = {n: [i for i, (s, pos) in end.items() if s == n and i not in start] for n in ['p', 'sp0']}
        assert len(new['p']) == 20 and len(new['sp0']) == 10 and min(new['p'] + new['sp0']) > max(start), \
            (new, max(start))
        # the counts of T, which the resumed run makes, include them
        for n, before, after in [('p', 50, 70), ('sp0', 30, 40)]:
            assert [int(r[1]) for r in rows(n)] == [before] * SAVED + [after] * (TOTAL - SAVED + 1), rows(n)
    else:
        assert False, case


# the species in a frame of the viz output of b
def viz_species(iteration):
    with open(os.path.join(VIZ_B, 'Scene.ascii.' + '%02d' % iteration + '.dat')) as f:
        return set(line.split()[0] for line in f.read().splitlines())


# whether a row's time is that of the iteration
def is_at(time, iteration):
    return abs(float(time) - iteration * 1e-6) < 1e-12


def run_case(case):
    model = build_model()
    model.load_checkpoint(CHECKPOINT)
    change(model, case)
    model.initialize()
    if case == 'memory_limit':
        # the memory check runs in a thread of its own, at once from initialize() on, and ends the
        # process with exit code 1; this thread waits meanwhile and does nothing with the model; if
        # the limit were not applied, it would go on to the end with exit code 0
        time.sleep(10)
    start = molecules(model)
    after_initialize(model, case)
    model.run_iterations(TOTAL - SAVED)
    end = molecules(model)
    model.end_simulation()
    check_case(case, start, end)


CASES = [
    'none', 'D_parked_volume', 'D_waiting_volume', 'D_parked_surface', 'D_zero',
    'new_rule_parked', 'new_rule_diffusing', 'new_species', 'new_release_site', 'new_release_site_before_T',
    'changed_release_site', 'new_viz_output', 'new_count', 'new_count_existing_file',
    'table_later_entry', 'table_to_fixed_rate', 'partition_sizes', 'other_config_fields',
    'changed_viz_output', 'notifications_and_warnings', 'run_control', 'memory_limit',
    'release_molecules_after_initialize',
]
EXIT_CODES = {'memory_limit': 1}


def run_child(args, cwd, exit_code = 0):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    assert res.returncode == exit_code, \
        ' '.join(args) + ' gave exit code ' + str(res.returncode) + ' in ' + cwd + ':\n' + res.stdout + res.stderr
    return res


HIGH_PROBABILITY_WARNING = 'Warning: There was a bimolecular reaction with probability p > 0.5 and p < 1.0.'
SIGALRM_CONTINUE = \
    'Signal SIGALRM detected - periodic or time limit elapsed, scheduling a checkpoint and continuing simulation.'


# what the children printed; the line of the resume comes whatever iteration_report is
def check_printouts(case, res):
    out, err = res.stdout.splitlines(), res.stderr.splitlines()
    periodic = [line for line in out if line.startswith('Iterations: ') and not line.endswith('(resuming a checkpoint)')]
    probability_set = [line for line in out if line.startswith('notification: Probability ')]
    warned = any(line.startswith(HIGH_PROBABILITY_WARNING) for line in err)
    if case == 'none':
        assert 'Iterations: 10 of 20 (resuming a checkpoint)' in out and periodic and \
            periodic[-1].startswith('Iterations: 20 of 20 ('), out
        assert len(probability_set) == 1 and probability_set[0].endswith(' at time 15.'), probability_set
        assert not warned, err
    elif case == 'notifications_and_warnings':
        assert periodic == [] and probability_set == [] and warned, (periodic, probability_set, err)
    elif case == 'run_control':
        assert 'Iterations: 10 of 100 (resuming a checkpoint)' in out and SIGALRM_CONTINUE in out and \
            periodic and periodic[-1].startswith('Iterations: 20 of 100 ('), out
    elif case == 'memory_limit':
        assert any(line.startswith('error: Memory limit of 0 GB reached') for line in err), err


def final_count(case_dir, name):
    with open(os.path.join(case_dir, REACT_DATA, name + '.dat')) as f:
        return int(f.read().splitlines()[-1].split()[1])


if __name__ == '__main__':
    if '--stopped' in sys.argv:
        run_stopped()
        sys.exit(0)
    if '--case' in sys.argv:
        run_case(sys.argv[sys.argv.index('--case') + 1])
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    shutil.rmtree('stopped', ignore_errors = True)
    os.makedirs('stopped')
    run_child([this_file, '--stopped'], 'stopped')

    cases_dir = os.path.abspath('cases')
    shutil.rmtree(cases_dir, ignore_errors = True)
    for case in CASES:
        d = os.path.join(cases_dir, case)
        shutil.copytree('stopped', d)
        check_printouts(case, run_child([this_file, '--case', case], d, EXIT_CODES.get(case, 0)))
        print('Case ' + case + ' passed.')

    # the table's entry of 15 us converts nearly all a; without the table's 1e6 /s, most v stay
    none = os.path.join(cases_dir, 'none')
    a_none, a_table = final_count(none, 'a'), final_count(os.path.join(cases_dir, 'table_later_entry'), 'a')
    assert a_table < a_none / 10, (a_table, a_none)
    v_none, v_fixed = final_count(none, 'v'), final_count(os.path.join(cases_dir, 'table_to_fixed_rate'), 'v')
    assert v_fixed > 10 * max(v_none, 1), (v_fixed, v_none)
    print('Cases table_later_entry and table_to_fixed_rate passed: a ' + str(a_none) + ' -> ' + str(a_table) +
          ', v ' + str(v_none) + ' -> ' + str(v_fixed) + '.')

    print('Passed: all ' + str(len(CASES)) + ' cases.')
