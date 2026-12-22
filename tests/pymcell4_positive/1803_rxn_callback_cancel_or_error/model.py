#!/usr/bin/env python3

# A reaction whose callback returns True, or raises an error, leaves everything as if it had not
# happened: the same molecules (IDs, species, orientations, free tiles) and the same counts.
#
# One small model per kind of reaction, volume and surface molecules, seed 1:
# - 10 iterations in which the callback cancels every reaction,
# - 10 iterations in which it cancels every second one,
# - then it raises an error at the next reaction, which ends the call.
# After each part, the molecules and the counts must be those of the reactions that went ahead.
# At the end, a release fills all tiles of the membrane that should be free, which also checks that
# no molecule lost its tile and no removed product kept one.
#
# The rules are in BNGL. Reactions with surface classes and rules with orientations have no BNGL form
# and use the Python API.

import sys
import os

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

UP, DOWN = m.Orientation.UP, m.Orientation.DOWN
ITERATIONS = 10  # in each part
EDGE = 0.1       # um, of the box
NUM_TILES = 768  # on its surface

# rule, rate, and for each species: how many are released, and the change by one reaction
A, B, C, A_OUT = 'A@CP', 'B@CP', 'C@CP', 'A@EC'
S, T, U = 'S@PM', 'T@PM', 'U@PM'
R_UP, R_DOWN, L = 'R(l,o~UP)@PM', 'R(l,o~DOWN)@PM', 'L(r)@CP'
BNGL_KINDS = [
    # one reactant
    ('A -> C', 2e4, {A: (200, -1), C: (0, 1)}),
    ('S -> T', 2e4, {S: (200, -1), T: (0, 1)}),
    ('R(o~UP) -> R(o~DOWN)', 2e4, {R_UP: (200, -1), R_DOWN: (0, 1)}),
    ('S -> T + U', 2e4, {S: (200, -1), T: (0, 1), U: (0, 1)}),
    ('S@PM -> C@CP', 2e4, {S: (200, -1), C: (0, 1)}),
    ('@PM:L(r!1).R(l!1) -> L(r)@CP + R(l)@PM', 2e4, {'@PM:L(r!1).R(l!1,o~UP)': (200, -1), L: (0, 1), R_UP: (0, 1)}),
    # a volume molecule with a volume molecule
    ('A + B -> C', 1e8, {A: (200, -1), B: (200, -1), C: (0, 1)}),
    ('A + B -> A + C', 1e8, {A: (200, 0), B: (200, -1), C: (0, 1)}),
    # a volume molecule with a surface molecule
    ('A@IN + S -> T', 1e8, {A: (200, -1), S: (200, -1), T: (0, 1)}),
    ('A@IN + S -> C@IN + S', 1e8, {A: (200, -1), S: (200, 0), C: (0, 1)}),
    ('A@IN + S -> A@IN + T', 1e8, {A: (200, 0), S: (200, -1), T: (0, 1)}),
    ('A@IN + S -> A@OUT + S', 1e8, {A: (200, -1), S: (200, 0), A_OUT: (0, 1)}),
    ('A@IN + S -> T + U', 1e8, {A: (200, -1), S: (200, -1), T: (0, 1), U: (0, 1)}),
    ('A@IN + R(o~UP) -> A@IN + R(o~DOWN)', 1e8, {A: (200, 0), R_UP: (200, -1), R_DOWN: (0, 1)}),
    ('L(r)@IN + R(l) -> L(r!1).R(l!1)', 1e8, {L: (200, -1), R_UP: (200, -1), 'L(r!1)@CP.R(l!1,o~UP)@PM': (0, 1)}),
    # two surface molecules
    ('S + T -> U', 30, {S: (200, -1), T: (200, -1), U: (0, 1)}),
    ('S + S -> 0', 30, {S: (200, -2)}),
    ('S + R(o~UP) -> S + R(o~DOWN)', 30, {S: (200, 0), R_UP: (200, -1), R_DOWN: (0, 1)}),
    # two surface molecules on two membranes
    ('S@PM + T@PM2 -> U@PM + S@PM2', 2e5, {S: (200, -1), 'T@PM2': (200, -1), U: (0, 1), 'S@PM2': (0, 1)}),
]


def new_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = 1000
    model.config.intermembrane_interaction_radius = 0.02
    return model


def add_box(model, name, edge, membrane = '', x = 0.25):
    # around x = 0.25, away from the borders of the subpartitions, which are at 0 and 0.5 um
    box = m.geometry_utils.create_box(name, edge)
    box.translate((x, 0, 0))
    box.is_bngl_compartment = True
    if membrane:
        box.surface_compartment_name = membrane
    model.add_geometry_object(box)
    return box


def bngl_model(rule, rate, species):
    two_membranes = 'PM2' in rule
    bngl = 'begin parameters\n'
    bngl += ''.join('  MCELL_DIFFUSION_CONSTANT_3D_%s 1e-6\n' % name for name in 'ABCL')
    bngl += ''.join('  MCELL_DIFFUSION_CONSTANT_2D_%s 1e-7\n' % name for name in 'STUR')
    bngl += 'end parameters\n'
    bngl += 'begin molecule types\n  A\n  B\n  C\n  L(r)\n  S\n  T\n  U\n  R(l,o~UP~DOWN)\nend molecule types\n'
    bngl += 'begin compartments\n  EC 3 1\n  PM 2 1 EC\n  CP 3 1 PM\n'
    if two_membranes:
        bngl += '  PM2 2 1 EC\n  CP2 3 1 PM2\n'
    bngl += 'end compartments\n'
    bngl += 'begin seed species\n'
    bngl += ''.join('  %s %d\n' % (name, released) for name, (released, _) in species.items() if released)
    bngl += 'end seed species\n'
    bngl += 'begin reaction rules\n  rxn: %s %g\nend reaction rules\n' % (rule, rate)

    model = new_model()
    add_box(model, 'EC', 0.4)
    box = add_box(model, 'CP', EDGE, 'PM')
    if two_membranes:
        add_box(model, 'CP2', EDGE, 'PM2', 0.25 + EDGE + 0.01)
    with open('model.bngl', 'w') as f:
        f.write(bngl)
    model.load_bngl('model.bngl')
    rxn = model.find_reaction_rule('rxn')
    rxn.is_intermembrane_surface_reaction = two_membranes
    return model, box, rxn


# with a surface class or with orientations; A is inside the box, whose walls face outwards
def api_model(reactants, products, rate, released, border = False):
    model = new_model()
    box = m.geometry_utils.create_box('CP', EDGE)
    for name in 'AC':
        model.add_species(m.Species(name = name, diffusion_constant_3d = 1e-6))
    for name in 'STU':
        model.add_species(m.Species(name = name, diffusion_constant_2d = 1e-7))
    region = box
    if 'sc' in [name for name, _ in reactants]:
        sc = m.SurfaceClass(name = 'sc', type = m.SurfacePropertyType.REACTIVE)
        model.add_surface_class(sc)
        if border:
            # S is released around a patch with the surface class, and reacts at the patch's border
            patch = m.SurfaceRegion('patch', [0, 1], surface_class = sc)
            region = m.SurfaceRegion('rest', list(range(2, 12)))
            box.surface_regions = [patch, region]
        else:
            box.surface_class = sc
    model.add_geometry_object(box)
    rxn = m.ReactionRule(
        name = 'rxn', reactants = [m.Complex(name, orientation = o) for name, o in reactants],
        products = [m.Complex(name, orientation = o) for name, o in products], fwd_rate = rate)
    model.add_reaction_rule(rxn)
    for name in released:
        model.add_release_site(m.ReleaseSite(
            name = 'rel_' + name, complex = m.Complex(name, orientation = UP) if name == 'S' else m.Complex(name),
            region = region, number_to_release = 200))
    return model, box, rxn


API_KINDS = [
    # with a surface class
    ('A + sc -> C', ([('A', DOWN), ('sc', UP)], [('C', DOWN)], 1e7, 'A'), {'A': (200, -1), 'C': (0, 1)}),
    ('A + sc -> T', ([('A', DOWN), ('sc', UP)], [('T', UP)], 1e7, 'A'), {'A': (200, -1), 'T': (0, 1)}),
    ('A + sc -> 0', ([('A', DOWN), ('sc', UP)], [], 1e7, 'A'), {'A': (200, -1)}),
    ('S + sc -> T', ([('S', UP), ('sc', UP)], [('T', UP)], 2e4, 'S'), {'S': (200, -1), 'T': (0, 1)}),
    ('S + sc -> 0, at the border', ([('S', UP), ('sc', UP)], [], 1e4, 'S', True), {'S': (200, -1)}),
    # the orientations change
    ('A + S -> A + S, A crosses the membrane', ([('A', DOWN), ('S', UP)], [('A', UP), ('S', UP)], 1e8, 'AS'), {'A': (200, 0), 'S': (200, 0)}),
    ('S -> S, S flips', ([('S', UP)], [('S', DOWN)], 2e4, 'S'), {'S': (200, 0)}),
    ('A + S -> A + S, S flips', ([('A', DOWN), ('S', UP)], [('A', DOWN), ('S', DOWN)], 1e8, 'AS'), {'A': (200, 0), 'S': (200, 0)}),
]


class CallbackError(Exception):
    pass


def check(kind, model, box, rxn, species):
    rxn_count = m.Count(name = 'rxns', expression = m.CountTerm(reaction_rule = rxn))
    model.add_count(rxn_count)
    counts = {}
    for i, name in enumerate(species):
        counts[name] = m.Count(name = 'species_%d' % i, expression = m.CountTerm(species_pattern = m.Complex(name)))
        model.add_count(counts[name])
    model.initialize()

    calls = {'all': 0, 'went ahead': 0}
    part = ''

    def callback(rxn_info, context):
        calls['all'] += 1
        if part == 'cancel all':
            return True
        if part == 'cancel every second' and calls['all'] % 2 == 0:
            return True
        if part == 'raise an error':
            raise CallbackError()
        calls['went ahead'] += 1

    model.register_reaction_callback(callback, None, rxn)

    def molecules():
        res = {}
        for id in model.get_molecule_ids():
            mol = model.get_molecule(id)
            res[id] = (model.get_species_name(mol.species_id), mol.orientation)
            # the box is the only place where volume molecules are released
            if mol.type == m.MoleculeType.VOLUME and res[id][0] in species and species[res[id][0]][0] and calls['went ahead'] == 0:
                assert abs(mol.pos3d[0] - box_x) <= EDGE / 2 and max(abs(mol.pos3d[1]), abs(mol.pos3d[2])) <= EDGE / 2
        return res

    def check_numbers(mols):
        for name, (released, change) in species.items():
            expected = released + change * calls['went ahead']
            there = len([1 for mol_name, _ in mols.values() if mol_name == name])
            assert there == expected, '%s, %s: %d %s instead of %d' % (kind, part, there, name, expected)
            counted = counts[name].get_current_value()
            assert counted == expected, '%s, %s: %g %s counted instead of %d' % (kind, part, counted, name, expected)
        assert len(mols) == sum(released + change * calls['went ahead'] for released, change in species.values())
        counted = rxn_count.get_current_value()
        assert counted == calls['went ahead'], '%s, %s: %g reactions counted instead of %d' % (kind, part, counted, calls['went ahead'])

    box_x = 0.25 if box.is_bngl_compartment else 0
    # the seed species are released in the first iteration, before anything reacts
    part = 'cancel all'
    first = None
    for _ in range(ITERATIONS):
        model.run_iterations(1)
        mols = molecules()
        first = first or mols
        assert mols == first, kind + ': the molecules changed although every reaction was cancelled'
        check_numbers(mols)
    assert len(mols) == sum(released for released, _ in species.values())
    assert calls['all'] >= 5, '%s: only %d reactions were cancelled' % (kind, calls['all'])

    part = 'cancel every second'
    model.run_iterations(ITERATIONS)
    check_numbers(molecules())
    assert calls['went ahead'] >= 2, '%s: only %d reactions went ahead' % (kind, calls['went ahead'])

    part = 'raise an error'
    iteration = 2 * ITERATIONS
    try:
        while iteration < 300:
            model.run_iterations(1)
            iteration += 1
        assert False, kind + ': no error'
    except CallbackError:
        pass
    mols = molecules()
    check_numbers(mols)

    # all tiles of the box that should be free are free
    on_box = [1 for id in mols if model.get_molecule(id).type == m.MoleculeType.SURFACE and
        model.get_molecule(id).geometry_object is box]
    model.release_molecules(m.ReleaseSite(
        name = 'fill', complex = m.Complex('U', orientation = UP), region = box,
        number_to_release = NUM_TILES - len(on_box), release_time = iteration * model.config.time_step))
    assert len(model.get_molecule_ids()) == len(mols) + NUM_TILES - len(on_box)
    print('%-45s %3d callbacks, %3d reactions' % (kind, calls['all'], calls['went ahead']))
    model.end_simulation()


for rule, rate, species in BNGL_KINDS:
    check(rule, *bngl_model(rule, rate, species), species)

for kind, args, species in API_KINDS:
    check(kind, *api_model(*args), species)
