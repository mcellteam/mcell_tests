#!/usr/bin/env python3

# Two definitions of one molecule type with different components (decision 4A of 2026-12-14,
# TODO §13.19), volume molecules, no simulation:
# - model.bngl defines A(b) without a diffusion constant, and this file adds the simple species
#   A with one. Model.initialize() used to replace the list's A(b) by the species' own molecule
#   type, which has no component, without a message, so that the component b was lost. It now
#   raises a ValueError that shows both definitions and says to set the values through
#   Model.find_elementary_molecule_type. This error isn't caught: the exit code is 1, and
#   test_description.toml checks its message in stderr.
# - Before that, two molecule types A of different components are added to another model, which
#   raises a ValueError at the second. Its message used to say "object of" twice and show
#   neither definition; it now shows both. This file prints it into stdout.

import sys
import os

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

# two molecule types A, one with the component b, added to a model
model_added = m.Model()
model_added.add_elementary_molecule_type(m.ElementaryMoleculeType(
    'A', components = [m.ComponentType('b')], diffusion_constant_3d = 1e-6))
try:
    model_added.add_elementary_molecule_type(m.ElementaryMoleculeType('A', diffusion_constant_3d = 1e-6))
    print('No error for the second molecule type A.')
except ValueError as e:
    print('Error for the second molecule type A:')
    print(str(e))

# A(b) from model.bngl without a diffusion constant, and the simple species A with one
model = m.Model()
model.load_bngl(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'model.bngl'))
model.add_species(m.Species(name = 'A', diffusion_constant_3d = 1e-6))
model.initialize()
print('Model.initialize() did not refuse the two definitions of A.')
