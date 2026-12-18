#!/usr/bin/env python3

# With config.checkpoint_at_run_iterations_end, every checkpoint whose iteration MCell chooses is
# saved where a call of run_iterations() ends (decision 1B of 2026-12-18), and a resume from a
# checkpoint that holds such requests not saved yet makes them again and is byte-identical
# (decision 9A).
#
# Volume molecules only: 1,000 A -> B at 2e4 /s in a closed 1 um box, 60 iterations of 1 us,
# seed 1, counts of A and B in every iteration, ASCII frames every 5 iterations. The run loop
# calls run_iterations(10) six times, so the calls end at 10, 20, ..., 60. The requests:
# - schedule_checkpoint(0) after initialize(), before the first call: saved at 0;
# - schedule_checkpoint(0) between the calls, at 10: saved at 10, by the second call first;
# - the checkpoint function, at the save at 10, asks schedule_checkpoint(0) for the folder
#   'checkpoints/from_function': saved at 20, the end of the call whose first iteration is being
#   saved, not with the checkpoints of 10;
# - schedule_checkpoint(15), an explicit iteration: saved at 15, in the middle of the second call;
# - a reaction callback, at its first reaction from 13 us on: schedule_checkpoint(0), saved at 20;
#   from 23 us on: SIGUSR1, saved at 30; from 33 us on: save_checkpoint(), saved at 40; from 43 us
#   on: another thread asks schedule_checkpoint() for the iteration that runs, which has started,
#   so it is saved at 50, with a warning; from 53 us on: SIGUSR2, saved at 60 by end_simulation(),
#   which stops there.
# The checkpoint function writes into each checkpoint the context that a resumed run needs, the
# next action of the reaction callback, and records each save: iteration, folder, triggers and
# continue_simulation.
#
# Runs, each in a child process and a folder of its own:
# - 'uninterrupted': saves EXPECTED; its only warning is the one of the request saved at 50;
# - 'stopped': the same, but its checkpoint at 15 stops the simulation; it_15 holds the two
#   requests for 20 that are not saved yet;
# - the test's folder: a copy of the outputs of 'stopped', resumed from it_15 by build_model(),
#   Model.load_checkpoint() and the run loop, with the calls ending at 20, ..., 60. It must save
#   the checkpoints of 'uninterrupted' from 20 on, and write its count files, frames and
#   checkpoints, byte for byte, except the state files of it_00 and it_10, which hold the request
#   for 15 not saved yet, with continue_simulation True in 'uninterrupted' and False in 'stopped'.
# The tester compares the test folder's count files and last frame with ref_react_data_4 and
# ref_viz_data_4.

import sys
import os
import json
import math
import shutil
import signal
import subprocess
import threading
import filecmp

MCELL_PATH = os.environ.get('MCELL_PATH', '')
if MCELL_PATH:
    sys.path.append(os.path.join(MCELL_PATH, 'lib'))
else:
    print("Error: variable MCELL_PATH that is used to find the mcell library was not set.")
    sys.exit(1)

import mcell as m

TOTAL = 60
CALL = 10  # iterations of each call of run_iterations()
EXPLICIT = 15  # an explicit checkpoint, in the middle of the second call
CHECKPOINTS = os.path.join('checkpoints', 'seed_00001')
FROM_FUNCTION = os.path.join('checkpoints', 'from_function')
CONTEXT = 'context.json'
SAVES = 'saves.json'

# the reaction callback's actions, each at its first reaction from the time given (in us) on
ACTIONS = [(13, 'schedule_0'), (23, 'sigusr1'), (33, 'save_checkpoint'), (43, 'thread_started_iteration'),
           (53, 'sigusr2')]

SC = 'CheckpointTrigger.SCHEDULE_CHECKPOINT'
# iteration, folder, triggers and continue_simulation of each save
EXPECTED = [
    [0, 'it_00', [SC], True],
    [10, 'it_10', [SC], True],
    [15, 'it_15', [SC], True],
    [20, 'from_function', [SC], True],
    [20, 'it_20', [SC], True],
    [30, 'it_30', ['CheckpointTrigger.SIGUSR1'], True],
    [40, 'it_40', ['CheckpointTrigger.SAVE_CHECKPOINT'], True],
    [50, 'it_50', [SC], True],
    [60, 'it_60', ['CheckpointTrigger.SIGUSR2'], False],
]
MOVED_WARNING = \
    'warning: Model.schedule_checkpoint was called for iteration 43, but iteration 43 had already started ' \
    'when the simulation took up the request. The checkpoint is saved at the start of iteration 50 instead.'


def build_model():
    model = m.Model()
    model.config.time_step = 1e-6
    model.config.seed = 1
    model.config.total_iterations = TOTAL
    model.config.checkpoint_at_run_iterations_end = True

    box = m.geometry_utils.create_box('box', 1.0)
    model.add_geometry_object(box)
    a = m.Species(name = 'A', diffusion_constant_3d = 1e-6)
    b = m.Species(name = 'B', diffusion_constant_3d = 1e-6)
    model.add_species(a)
    model.add_species(b)
    model.add_reaction_rule(m.ReactionRule(name = 'rxn_ab', reactants = [a.inst()], products = [b.inst()],
                                           fwd_rate = 2e4))
    model.add_release_site(m.ReleaseSite(name = 'rel_a', complex = a.inst(), region = box, number_to_release = 1000))
    for s in [a, b]:
        model.add_count(m.Count(
            name = s.name, expression = m.CountTerm(species_pattern = s.inst()),
            file_name = './react_data/seed_00001/' + s.name + '.dat', every_n_timesteps = 1))
    model.add_viz_output(m.VizOutput(
        mode = m.VizMode.ASCII, output_files_prefix = './viz_data/seed_00001/Scene', every_n_timesteps = 5))
    return model


class Run:
    def __init__(self, model, next_action):
        self.model = model
        self.next_action = next_action
        self.saves = []

    def on_checkpoint(self, info, ctx):
        folder = os.path.basename(os.path.normpath(info.dir))
        assert folder.startswith('.tmp_'), info.dir
        self.saves.append([info.iteration, folder[len('.tmp_'):], [str(t) for t in info.triggers],
                           info.continue_simulation])
        with open(os.path.join(info.dir, CONTEXT), 'w') as f:
            json.dump({'next_action': self.next_action}, f)
        if info.iteration == CALL:
            self.model.schedule_checkpoint(0, True, FROM_FUNCTION)

    def on_reaction(self, info, ctx):
        if self.next_action >= len(ACTIONS) or info.time < ACTIONS[self.next_action][0] * 1e-6:
            return
        action = ACTIONS[self.next_action][1]
        self.next_action += 1
        if action == 'schedule_0':
            self.model.schedule_checkpoint(0, True)
        elif action == 'sigusr1':
            os.kill(os.getpid(), signal.SIGUSR1)
        elif action == 'save_checkpoint':
            self.model.save_checkpoint()
        elif action == 'thread_started_iteration':
            # the iteration of this reaction, which has started; the callback waits for the thread
            started = math.floor(info.time / 1e-6 + 1e-9)
            t = threading.Thread(target = lambda: self.model.schedule_checkpoint(started, True))
            t.start()
            t.join()
        elif action == 'sigusr2':
            os.kill(os.getpid(), signal.SIGUSR2)

    def register_reaction_callback(self):
        self.model.register_reaction_callback(
            self.on_reaction, None, self.model.find_reaction_rule('rxn_ab'))

    # the calls of run_iterations() end at multiples of CALL; a call that returns early stopped
    # at a checkpoint
    def run_loop(self):
        it = self.model.config.initial_iteration
        while it < TOTAL:
            n = CALL - it % CALL
            done = self.model.run_iterations(n)
            it += done
            if done < n:
                break
            if it == CALL and self.model.config.initial_iteration == 0:
                self.model.schedule_checkpoint(0, True)
        self.model.end_simulation()
        with open(SAVES, 'w') as f:
            json.dump(self.saves, f)


def run_mode(mode):
    model = build_model()
    if mode == 'resume':
        checkpoint_dir = os.path.join(CHECKPOINTS, 'it_' + str(EXPLICIT))
        model.load_checkpoint(checkpoint_dir)
        with open(os.path.join(checkpoint_dir, CONTEXT)) as f:
            run = Run(model, json.load(f)['next_action'])
    else:
        run = Run(model, 0)
    model.register_checkpoint_callback(run.on_checkpoint, None)
    model.initialize()
    run.register_reaction_callback()
    if mode != 'resume':
        model.schedule_checkpoint(EXPLICIT, mode == 'uninterrupted')
        model.schedule_checkpoint(0, True)
    run.run_loop()


def run_child(args, cwd):
    res = subprocess.run([sys.executable] + args, cwd = cwd, capture_output = True, text = True)
    assert res.returncode == 0, ' '.join(args) + ' failed in ' + cwd + ':\n' + res.stdout + res.stderr
    return res


def warnings_of(res):
    return [l for l in res.stderr.splitlines() if l.startswith('warning: ')]


def saves_of(d):
    with open(os.path.join(d, SAVES)) as f:
        return json.load(f)


def output_files(root):
    res = set()
    for sub in ['react_data', 'viz_data', 'checkpoints']:
        for d, dirs, files in os.walk(os.path.join(root, sub)):
            dirs[:] = [x for x in dirs if x != '__pycache__']
            res.update(os.path.relpath(os.path.join(d, f), root) for f in files)
    return res


# the state files that hold the request for EXPLICIT, which only 'uninterrupted' continues
DIFFER_BY_REQUEST = [os.path.join(CHECKPOINTS, 'it_' + i, 'simulation_state.bin') for i in ['00', '10']]


def compare_runs(expected_dir, resumed_dir):
    files_e = output_files(expected_dir)
    files_r = output_files(resumed_dir)
    assert files_e == files_r, \
        'The runs wrote different files.\nOnly ' + expected_dir + ': ' + str(sorted(files_e - files_r)) + \
        '\nOnly ' + resumed_dir + ': ' + str(sorted(files_r - files_e))
    differ = [f for f in sorted(files_e)
              if not filecmp.cmp(os.path.join(expected_dir, f), os.path.join(resumed_dir, f), shallow = False)]
    assert differ == DIFFER_BY_REQUEST, \
        'Files of ' + resumed_dir + ' that differ from those of ' + expected_dir + ':\n' + '\n'.join(differ)
    return len(files_e) - len(differ)


if __name__ == '__main__':
    if '--mode' in sys.argv:
        run_mode(sys.argv[sys.argv.index('--mode') + 1])
        sys.exit(0)

    this_file = os.path.abspath(__file__)
    for d in ['uninterrupted', 'stopped', 'react_data', 'viz_data', 'checkpoints', SAVES]:
        if os.path.isdir(d):
            shutil.rmtree(d)
        elif os.path.exists(d):
            os.remove(d)

    os.makedirs('uninterrupted')
    res = run_child([this_file, '--mode', 'uninterrupted'], 'uninterrupted')
    assert saves_of('uninterrupted') == EXPECTED, 'uninterrupted saved ' + str(saves_of('uninterrupted'))
    assert warnings_of(res) == [MOVED_WARNING], 'uninterrupted warned ' + str(warnings_of(res))
    assert 'Iteration 60, simulation finished successfully, terminated with a checkpoint' in res.stdout

    os.makedirs('stopped')
    res = run_child([this_file, '--mode', 'stopped'], 'stopped')
    expected_stopped = EXPECTED[:3]
    expected_stopped[2] = expected_stopped[2][:3] + [False]
    assert saves_of('stopped') == expected_stopped, 'stopped saved ' + str(saves_of('stopped'))
    assert warnings_of(res) == [], 'stopped warned ' + str(warnings_of(res))
    assert 'Iteration 15, simulation finished successfully, terminated with a checkpoint' in res.stdout

    for sub in ['react_data', 'viz_data', 'checkpoints']:
        shutil.copytree(os.path.join('stopped', sub), sub)
    res = run_child([this_file, '--mode', 'resume'], '.')
    expected_resumed = [s for s in EXPECTED if s[0] > EXPLICIT]
    assert saves_of('.') == expected_resumed, 'the resumed run saved ' + str(saves_of('.'))
    assert warnings_of(res) == [MOVED_WARNING], 'the resumed run warned ' + str(warnings_of(res))
    n = compare_runs('uninterrupted', '.')
    print('Each checkpoint was saved where expected, and the resume wrote the ' + str(n) +
          ' other count, visualization and checkpoint files of the uninterrupted run.')
