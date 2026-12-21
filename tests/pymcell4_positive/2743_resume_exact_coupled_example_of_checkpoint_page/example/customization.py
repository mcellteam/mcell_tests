import json
import multiprocessing
import os

# MCell and the partner exchange data after each call of run_iterations
EXCHANGE_EVERY = 10

# MCell's end of the pipe to the partner
partner_conn = None


def partner(mcell_conn, checkpoint_dir):
    # stands in for another simulator: its state x follows MCell's count of a,
    # and gives the rate of a_b_to_c
    x = 0.0
    if checkpoint_dir is not None:
        # a resumed partner starts from the state it saved into the checkpoint
        with open(os.path.join(checkpoint_dir, 'partner.json')) as f:
            x = json.load(f)['x']
    while True:
        message = mcell_conn.recv()
        if message[0] == 'count':
            x += 0.1 * (message[1] - x)
            mcell_conn.send(1e8 * (1 + x / 1000))
        elif message[0] == 'save':
            with open(os.path.join(message[1], 'partner.json'), 'w') as f:
                json.dump({'x': x}, f)
            mcell_conn.send('saved')
        else:
            return


def exchange(model, iteration):
    # MCell sends the count of a, the partner returns the rate of a_b_to_c
    count = model.find_count('a').get_current_value()
    partner_conn.send(('count', count))
    rate = partner_conn.recv()
    model.find_reaction_rule('a_b_to_c').fwd_rate = rate
    print(f'exchange at iteration {iteration}: count of a {count:g}, rate of a_b_to_c {rate:g}')


def stop_at_time(info, context):
    # asks once for a checkpoint at an iteration that MCell chooses, and a stop there
    if context['T'] is not None and info.time >= context['T']:
        context['T'] = None
        context['model'].schedule_checkpoint(0, continue_simulation=False)


def run_coupled(model, checkpoint_dir, T):
    global partner_conn
    # spawn starts the partner in a new Python process, on every platform; a daemon
    # process ends with this one, also after an error
    ctx = multiprocessing.get_context('spawn')
    partner_conn, mcell_conn = ctx.Pipe()
    partner_process = ctx.Process(
        target=partner, args=(mcell_conn, checkpoint_dir), daemon=True)
    partner_process.start()

    # registered in every run: a resumed run registers again the callbacks of the
    # run that saved its checkpoint
    model.register_reaction_callback(
        stop_at_time, {'model': model, 'T': T}, model.find_reaction_rule('a_b_to_c'))

    iteration = model.config.initial_iteration
    if checkpoint_dir is None:
        # a run from the start exchanges before its first call; a resumed run doesn't:
        # its checkpoint holds the result of the exchange at its iteration
        exchange(model, iteration)
    while iteration < model.config.total_iterations:
        done = model.run_iterations(EXCHANGE_EVERY)
        iteration += done
        if done < EXCHANGE_EVERY:
            break  # stopped at a checkpoint
        exchange(model, iteration)

    # end_simulation() may save a checkpoint, which needs the partner
    model.end_simulation()
    partner_conn.send(('stop',))
    partner_process.join()


def custom_save_checkpoint(model, info):
    # MCell saves only its own state: the partner saves its state into the checkpoint
    partner_conn.send(('save', info.dir))
    partner_conn.recv()


def custom_resume_and_run(model, checkpoint_dir):
    model.initialize()
    run_coupled(model, checkpoint_dir, None)
