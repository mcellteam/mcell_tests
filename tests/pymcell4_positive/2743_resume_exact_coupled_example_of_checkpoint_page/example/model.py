import os
import sys

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print('Error: variable MCELL_PATH that is used to find the mcell library was not set.')
    sys.exit(1)

import mcell as m

import customization

# the partner's process imports this file again: the model is built and run only
# when the file is run
if __name__ == '__main__':
    # with an argument T, the run stops at a checkpoint that the first reaction
    # from T µs on asks for
    T = float(sys.argv[1]) * 1e-6 if len(sys.argv) > 1 else None

    model = m.Model()
    model.config.seed = 1
    model.config.time_step = 1e-6
    model.config.total_iterations = 40
    # checkpoints whose iteration MCell chooses are saved where the running call of
    # run_iterations ends, an exchange step
    model.config.checkpoint_at_run_iterations_end = True

    # volume molecules a and b react to c, at the rate that the partner sets
    a = m.Species(name='a', diffusion_constant_3d=1e-6)
    b = m.Species(name='b', diffusion_constant_3d=1e-6)
    c = m.Species(name='c', diffusion_constant_3d=1e-6)
    model.add_species(a)
    model.add_species(b)
    model.add_species(c)
    model.add_reaction_rule(m.ReactionRule(
        name='a_b_to_c', reactants=[a.inst(), b.inst()], products=[c.inst()], fwd_rate=1e8))

    box = m.geometry_utils.create_box('box', 1)
    model.add_geometry_object(box)

    model.add_release_site(m.ReleaseSite(
        name='rel_a', complex=a.inst(), region=box, number_to_release=5000))
    model.add_release_site(m.ReleaseSite(
        name='rel_b', complex=b.inst(), region=box, number_to_release=5000))

    for s in [a, b, c]:
        model.add_count(m.Count(
            name=s.name, expression=m.CountTerm(species_pattern=s.inst()),
            file_name='./react_data/seed_00001/' + s.name + '.dat'))

    model.add_viz_output(m.VizOutput(
        output_files_prefix='./viz_data/seed_00001/Scene', every_n_timesteps=10))

    # custom_save_checkpoint has the partner save its state into each checkpoint
    model.register_checkpoint_callback(
        lambda info, model: customization.custom_save_checkpoint(model, info), model)

    model.initialize()
    customization.run_coupled(model, None, T)
