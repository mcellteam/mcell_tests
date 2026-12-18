# This file contains hooks to override default MCell4 model
# code behavior for models generated from CellBlender

# The customization.py of examples/mcell4/hybrid_circadian_clock/mcell4_hybrid, with the run loop
# of the example's model.py moved here: custom_init_and_run runs it from the start,
# custom_resume_and_run from a checkpoint, and custom_save_checkpoint saves its state into each
# checkpoint. The loop keeps the copy number of R in Python as an ODE state and sets the rate of
# A_to_AR from it. For test 2741, as for test 2736 but with an exchange every 10 iterations: each
# call of run_iterations() simulates 10 iterations, and custom_config sets
# config.checkpoint_at_run_iterations_end. An argument names the signal that a molecule wall hit
# callback sends in the middle of a call, SIGUSR1 or SIGUSR2; the checkpoint that it asks for
# must be saved at the end of that call, an exchange step (custom_save_checkpoint checks it). The
# run asks for a continuing checkpoint at LATER_CHECKPOINT.
import sys
import os
import json
import signal
import shared
import mcell as m
import diffusion_constants

variant = ''
signal_name = None

def custom_argparse_and_parameters():
    # When uncommented, this function is called to parse 
    # custom commandline arguments.
    # It is executed before any of the automatically generated 
    # parameter values are set so one can override the parameter 
    # values here as well.
    # To override parameter values, add or overwrite an item in dictionary
    # shared.parameter_overrides, e.g. shared.parameter_overrides['SEED'] = 10
    
    if len(sys.argv) not in [4, 5] or sys.argv[1] != '-seed':
        sys.exit("Expected following arguments: -seed N [D10_all|D1000_all|D10_prm_loc|D1000_prm_loc] "
                 "[SIGUSR1|SIGUSR2, the signal sent in the middle of a call]")
        
    # overwrite value of seed defined in module parameters
    shared.parameter_overrides['SEED'] = int(sys.argv[2])
    
    # and remember selected variant,
    # cannot use parameter_overrides because its values must be always floats
    global variant, signal_name
    variant = sys.argv[3]
    if len(sys.argv) == 5:
        signal_name = sys.argv[4]


def custom_config(model):
    # When uncommented, this function is called to set custom
    # model configuration.
    # It is executed after the components defined in CellBlender were added
    # to the model, before the model is initialized. It is not called when
    # the model resumes from a checkpoint, whose files hold the changes it made.

    print("Seting diffusion constants to variant " + variant)
    diffusion_constants.set_diffusion_constants(model, variant)

    # every checkpoint whose iteration MCell chooses, a signal's too, is saved where a call of
    # run_iterations() ends, an exchange step
    model.config.checkpoint_at_run_iterations_end = True

    # the reaction counts that the run loop reads
    model.add_count(m.Count(
        name = "count_A_to_AR",
        expression = m.CountTerm(reaction_rule = model.find_reaction_rule('A_to_AR')),
        every_n_timesteps = 0))
    model.add_count(m.Count(
        name = "count_AR_to_0",
        expression = m.CountTerm(reaction_rule = model.find_reaction_rule('AR_to_0')),
        every_n_timesteps = 0))


# ---- the run loop of the example's model.py ----

ODE_UPDATE_INTERVAL = 10  # time steps
VOLUME = 4.1889930549057564 * 1e-15 # l
NA = 6.0221409e+23

LATER_CHECKPOINT = 7500
STATE_FILE = 'ode_state.json'

# the first wall hit of a molecule A from this iteration on sends the signal; R is not 0 any more
# then, so the checkpoint holds an ODE state that is not 0
SIGNAL_ITERATION = 6705

# the state of the loop, which custom_save_checkpoint saves
state = {}


def dR(dt, dR_due_A_to_AR, dR_due_AR_to_0, num_R, num_mRNA_R, unimol_mult):
    # dt - in [s]
    # num_mRNA_R - copy number
    # 
    # original reactions
    # A + R -> AR 1204 * uM_1_to_M_1 [1/M*1/s]
    #   -> R -> 0 rate depends on A -> same as 
    # R -> 0 0.2 [1/s]
    # mRNA_R -> mRNA_R + R  5 [1/s]
    # AR -> R 1
    #
    # how the amount of R should change (in copy number, float) 
    res = \
        +dR_due_A_to_AR \
        -(num_R * 0.2 * unimol_mult * dt) \
        +(num_mRNA_R * unimol_mult * 5 * dt) \
        +dR_due_AR_to_0
    return res


def compute_A_to_AR_rate(num_R, unimol_mult):
    # num_R - copy number (as float) - internally kept as 
    #         float but the rate computation uses an integer value of it
    #
    # original reaction: A + R -> AR 1204 * 1e6 [1/M*1/s]
    # changed to: A -> R rate(num_R)
    #
    num_R_copy_nr = int(num_R)
    
    rate = (1204 * 1e6) # 1/M*1/s 
    
    # N -> M 
    conc_R = num_R_copy_nr / NA / VOLUME  # M
    res = rate * conc_R * unimol_mult# 1/s
    return res


def r_dat_path():
    # imported here, after custom_argparse_and_parameters set the seed
    import parameters
    return './react_data/seed_' + str(parameters.SEED).zfill(5) + '/R.dat'


def run_loop(model, first):
    import parameters

    # molecule counts
    count_A = model.find_count('A')
    assert count_A
    count_AR = model.find_count('AR')
    assert count_AR
    count_mRNA_R = model.find_count('mRNA_R')
    assert count_mRNA_R

    # reactions
    rxn_A_to_AR = model.find_reaction_rule('A_to_AR')
    assert rxn_A_to_AR

    # reaction counts
    count_A_to_AR = model.find_count('count_A_to_AR')
    assert count_A_to_AR
    count_AR_to_0 = model.find_count('count_AR_to_0')
    assert count_AR_to_0

    def on_wall_hit(info, ctx):
        # sends the signal once, in the middle of a call
        if state['signal_iteration'] is not None or signal_name is None or \
                info.time < SIGNAL_ITERATION * parameters.TIME_STEP:
            return
        state['signal_iteration'] = int(info.time / parameters.TIME_STEP + 1e-9)
        os.kill(os.getpid(), getattr(signal, signal_name))
    model.register_mol_wall_hit_callback(on_wall_hit, None, species = model.find_species('A'))

    r_dat = state['r_dat']
    for i in range(first, int(parameters.ITERATIONS/ODE_UPDATE_INTERVAL)):
        
        if model.run_iterations(ODE_UPDATE_INTERVAL) == 0:
            # a checkpoint stopped the simulation at the start of this iteration
            break
        
        num_A = count_A.get_current_value()
        num_AR = count_AR.get_current_value()
        num_mRNA_R = count_mRNA_R.get_current_value()

        t = i * ODE_UPDATE_INTERVAL * parameters.TIME_STEP
            
        # get counts of reactions that affect R
        rxns_A_to_AR_curr = count_A_to_AR.get_current_value()
        dR_due_A_to_AR = -(rxns_A_to_AR_curr - state['rxns_A_to_AR_prev'])
        state['rxns_A_to_AR_prev'] = rxns_A_to_AR_curr
        
        rxns_AR_to_0_curr = count_AR_to_0.get_current_value()
        dR_due_AR_to_0 = rxns_AR_to_0_curr - state['rxns_AR_to_0_prev']
        state['rxns_AR_to_0_prev'] = rxns_AR_to_0_curr

        state['num_R'] += dR(ODE_UPDATE_INTERVAL * parameters.TIME_STEP, dR_due_A_to_AR, dR_due_AR_to_0,
                             state['num_R'], num_mRNA_R, parameters.unimol_mult)

        rate_A_to_R = compute_A_to_AR_rate(state['num_R'], parameters.unimol_mult)
        rxn_A_to_AR.fwd_rate = rate_A_to_R 

        if i % (parameters.SAMPLING_PERIODICITY/ODE_UPDATE_INTERVAL) == 0:
            r_dat.write("%.4f %8f\n" % (t, state['num_R']))
            r_dat.flush()

        # the loop index of the next iteration
        state['next'] = i + 1
        
    r_dat.close()

    model.end_simulation()


def custom_init_and_run(model):
    # When uncommented, this function is called after all the model
    # components defined in CellBlender were added to the model.
    # It allows to add additional model components before initialization 
    # is done and then to customize how simulation is ran.
    # The module parameters must be imported locally otherwise
    # changes to shared.parameter_overrides done elsewhere won't be applied.
    import parameters
    model.initialize()

    if parameters.DUMP:
        model.dump_internal_state()

    model.schedule_checkpoint(LATER_CHECKPOINT, True)

    state['num_R'] = 0.0 # initial value, model as float
    state['rxns_A_to_AR_prev'] = model.find_count('count_A_to_AR').get_current_value()
    assert state['rxns_A_to_AR_prev'] == 0
    state['rxns_AR_to_0_prev'] = model.find_count('count_AR_to_0').get_current_value()
    assert state['rxns_AR_to_0_prev'] == 0
    state['next'] = 0
    state['signal_iteration'] = None
    state['r_dat'] = open(r_dat_path(), 'w')

    run_loop(model, 0)


def custom_save_checkpoint(model, info):
    # the loop's state at the start of iteration info.iteration, an exchange step, and the size
    # of R.dat then
    assert state['next'] * ODE_UPDATE_INTERVAL == info.iteration, \
        'checkpoint at iteration ' + str(info.iteration) + ', not at the exchange step ' + \
        str(state['next'] * ODE_UPDATE_INTERVAL)
    with open(os.path.join(info.dir, STATE_FILE), 'w') as f:
        json.dump({'next': state['next'], 'num_R': state['num_R'],
                   'rxns_A_to_AR_prev': state['rxns_A_to_AR_prev'],
                   'rxns_AR_to_0_prev': state['rxns_AR_to_0_prev'],
                   'signal_iteration': state['signal_iteration'],
                   'r_dat_size': os.path.getsize(r_dat_path())}, f, indent = 1, sort_keys = True)


def custom_resume_and_run(model, checkpoint_dir):
    with open(os.path.join(checkpoint_dir, STATE_FILE)) as f:
        saved = json.load(f)

    model.initialize()
    assert model.config.initial_iteration == saved['next'] * ODE_UPDATE_INTERVAL

    state['num_R'] = saved['num_R']
    state['rxns_A_to_AR_prev'] = saved['rxns_A_to_AR_prev']
    state['rxns_AR_to_0_prev'] = saved['rxns_AR_to_0_prev']
    state['next'] = saved['next']
    state['signal_iteration'] = saved['signal_iteration']
    # R.dat as it was at the checkpoint: a run that ended later wrote rows after it
    r_dat = open(r_dat_path(), 'r+')
    r_dat.truncate(saved['r_dat_size'])
    r_dat.seek(saved['r_dat_size'])
    state['r_dat'] = r_dat

    run_loop(model, saved['next'])
