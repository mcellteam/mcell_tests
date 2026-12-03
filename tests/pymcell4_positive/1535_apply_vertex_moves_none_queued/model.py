#!/usr/bin/env python3

# Model.apply_vertex_moves() with no vertex move queued does nothing.
# With the default randomize_order, it used to end in a segmentation fault:
# shuffling an empty list of moves read far past its end.

import sys
import os

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

a = m.Species('a', diffusion_constant_3d = 1e-6)
box = m.geometry_utils.create_box('box', 1)

model = m.Model()
model.add_species(a)
model.add_geometry_object(box)
model.add_release_site(m.ReleaseSite('rel_a', a, region = box, number_to_release = 10))
model.config.total_iterations = 4

model.initialize()
vertex_0 = model.get_vertex(box, 0)

# nothing queued, with the default randomize_order and with each option set
assert model.apply_vertex_moves() == []
assert model.apply_vertex_moves(collect_wall_wall_hits = True) == []
assert model.apply_vertex_moves(randomize_order = False) == []
assert model.get_vertex(box, 0) == vertex_0

model.run_iterations(2)

# a queued move is still applied
model.add_vertex_move(box, 0, [0.01, 0, 0])
model.apply_vertex_moves()
moved = model.get_vertex(box, 0)
assert abs(moved[0] - (vertex_0[0] + 0.01)) < 1e-9 and moved[1:] == vertex_0[1:], str(moved)

# the applied move was removed from the queue, so nothing moves again
assert model.apply_vertex_moves() == []
assert model.get_vertex(box, 0) == moved

model.run_iterations(2)
model.end_simulation()
print('Passed: apply_vertex_moves() with no vertex move queued does nothing.')
