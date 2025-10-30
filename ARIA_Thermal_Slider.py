# -*- coding: utf-8 -*-
"""
ARIA Thermal Environments - Continuous Pleasure Rating (PsychoPy)

This script runs four modules (constant heat, short pulses, reference shift, periodic alternation)
and records a continuous 0–100 rating via a Slider. Optionally, it can run a simple probe-detection
task to index attention (spacebar responses to random visual probes).

HOW TO USE
----------
1) Install PsychoPy (https://www.psychopy.org/). Tested with 2023+.
2) Place this script and 'block_schedule.csv' in the same folder.
3) Launch PsychoPy Coder, open this .py file, press Run (green play).
4) You will be prompted for Participant ID. Data files are saved to 'data/'.
5) The script draws on timings from 'block_schedule.csv'. You can edit that CSV to adjust durations.

NOTES
-----
- This script does NOT control room temperature. It only displays on-screen cues and logs the times
  so the operator can synchronize environmental changes (e.g., via climate chamber control).
- If you want to send triggers to external devices, see the 'MARKERS' section for placeholders.
- Sampling rate: ratings logged on each frame (~60 Hz). You can downsample later if needed.
- Probe task (optional): set 'use_probes' in SETTINGS below.

Author: ARIA helper
"""

from psychopy import visual, core, event, data, gui, logging
from psychopy.visual import Slider
import csv, os, random

# ===========================
# SETTINGS (edit as needed)
# ===========================
use_probes = False            # True to enable random visual probes and RT recording; False for slider-only
probe_min_isi = 2.0           # minimum seconds between probes
probe_max_isi = 4.0           # maximum seconds between probes
window_size = [1280, 720]     # experiment window resolution
full_screen = True            # set False for development
bg_color = 'black'            # background
fg_color = 'white'            # text color
rating_start = 50             # initial slider position (0–100 scale; 50 ~ neutral)
save_every_n_frames = 1       # save rating each frame
schedule_file = 'block_schedule.csv'  # schedule CSV path

# ===========================
# DIALOG
# ===========================
exp_info = {
    'participant': '',
    'use_probes (y/n)': 'n' if not use_probes else 'y'
}
dlg = gui.DlgFromDict(exp_info, title='ARIA Thermal Environments')
if not dlg.OK:
    core.quit()

use_probes = str(exp_info.get('use_probes (y/n)', 'n')).strip().lower().startswith('y')
participant = exp_info.get('participant', '').strip() or 'pilot'

# ===========================
# OUTPUT PATHS
# ===========================
this_dir = os.path.dirname(os.path.abspath(__file__))
data_dir = os.path.join(this_dir, 'data')
os.makedirs(data_dir, exist_ok=True)

rating_out = os.path.join(data_dir, f'{participant}_ratings.csv')
probe_out = os.path.join(data_dir, f'{participant}_probes.csv')
logfile = os.path.join(data_dir, f'{participant}.log')
logging.console.setLevel(logging.WARNING)
lastLog = logging.LogFile(logfile, level=logging.EXP)

# ===========================
# WINDOW & STIMULI
# ===========================
win = visual.Window(size=window_size, fullscr=full_screen, color=bg_color, units='pix')
clock_global = core.Clock()

# Title / Instructions
title = visual.TextStim(win, text='ARIA Thermal Environments', color=fg_color, height=50, pos=(0, 300),wrapWidth=1100)
instr = visual.TextStim(win, text=(
    "Use the slider to continuously report your current thermal pleasure/displeasure in real time.\n"
    "0 = Extremely unpleasant, 50 = Neither unpleasant nor pleasant, 100 = Extremely pleasant.\n\n"
    ), color=fg_color, height=40, pos=(0, 100),wrapWidth=1200)


# Slider
slider = Slider(win, ticks=(0, 12.5, 25, 37.5, 50, 62.5, 75, 87.5, 100), labels=('0','12.5','25','37.5','50','62.5','75','87.5','100'),
                pos=(0, -200), size=(1900, 50), style=['rating'], color=fg_color)
slider.markerPos = rating_start
# ===========================
# 自定义刻度文字（下方）
# ===========================
# 滑块刻度对应的数值
tick_positions = [0, 12.5, 25, 37.5, 50, 62.5, 75, 87.5, 100]
# 对应的文字标签
tick_labels = ["Extremely unpleasant", "Very unpleasant", "unpleasant", "Slightly unpleasant", "Neutral",
               "Slightly pleasant", "Pleasant", "Very pleasant", "Extremely pleasant"]

# 滑块宽度和起始位置
slider_width = 1900
slider_start = -slider_width/2

# 将 0-100 映射到像素坐标
def value_to_x(val):
    return slider_start + (val / 100.0) * slider_width

# 创建文字刺激列表
tick_texts = []
for i, val in enumerate(tick_positions):
    x = value_to_x(val)
    tick_texts.append(
        visual.TextStim(win, text=tick_labels[i], pos=(x, -150), height=27, color=fg_color)
    )

# 在每一帧绘制滑块时，同时绘制这些文字
slider.draw()
for txt in tick_texts:
    txt.draw()

# Labels for slider extremes
label_left = visual.TextStim(win, text='The further left the slider, the more unpleasant', color='red', height=40,wrapWidth=2000, pos=(-690, -80))
label_right = visual.TextStim(win, text='The further right the slider, the more pleasant', color='blue', height=40,wrapWidth=2000, pos=(690, -80))

# Block/Phase label on screen
status_text = visual.TextStim(
    win, 
    text='', 
    color=fg_color, 
    height=32,
    pos=(0, 130),
    wrapWidth=2000
    )
timer_text = visual.TextStim(
    win,
    text='',
    color=fg_color,
    height=43,
    pos=(0, 40),
    wrapWidth=2000  # 设置比窗口宽度大即可
)


# Visual probe (white dot), shown briefly
probe_dot = visual.Circle(win, radius=15, fillColor='white', lineColor='white', pos=(0, -40))
probe_duration = 0.4  # seconds

# ===========================
# LOAD SCHEDULE
# ===========================
schedule = []
with open(os.path.join(this_dir, schedule_file), 'r', newline='', encoding='utf-8') as f:
    reader = csv.DictReader(f)
    for row in reader:
        # Required columns: module, phase, label, duration_sec
        try:
            row['duration_sec'] = float(row['duration_sec'])
        except Exception:
            continue
        schedule.append(row)

if not schedule:
    logging.error("Schedule is empty. Check 'block_schedule.csv'.")
    core.quit()

# ===========================
# WRITE HEADERS
# ===========================
with open(rating_out, 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['participant','time_global','module','phase','label','t_in_phase','rating'])

with open(probe_out, 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['participant','time_global','module','phase','label','event','rt'])

# ===========================
# UTILS
# ===========================
def draw_frame(module, phase, label, t_in_phase, t_left):
    title.draw()
    status_text.text = f'{module}  |  {phase}  |  {label}'
    status_text.draw()
    timer_text.text = f'Time elapsed in this phase: {t_in_phase:.1f}s   |   Time remaining: {t_left:.1f}s'

    timer_text.draw()
    slider.draw()
     # 绘制自定义刻度文字
    for txt in tick_texts:
        txt.draw()
    label_left.draw()
    label_right.draw()

def show_message(msg, wait_key=True, secs=None):
    m = visual.TextStim(win, text=msg, color=fg_color, height=40, wrapWidth=1100)
    m.draw()
    win.flip()
    if wait_key:
        event.waitKeys()
    elif secs is not None:
        core.wait(secs)

# ===========================
# START SCREEN
# ===========================
title.draw()
instr.draw()
slider.draw()
label_left.draw()
label_right.draw()
win.flip()
event.waitKeys()

# ===========================
# RUN
# ===========================
global_start = clock_global.getTime()

for seg in schedule:
    module = seg['module']
    phase = seg['phase']
    label = seg['label']
    dur = seg['duration_sec']

    # 判断当前模块是否使用探针
    current_use_probes = module in ['5(1).Probe', '5(2).Probe']

    # Reset clocks and probe
    phase_clock = core.Clock()
    next_probe_time = random.uniform(probe_min_isi, probe_max_isi) if current_use_probes else None
    probe_on = False
    probe_onset = None
    responded_this_probe = False

    # Instruction cue at the start of each phase
    show_message(f"{module} — {phase}\n\n{label}\n\n按空格键开始.", wait_key=True)

    # Reset slider position to 50 (neutral)
    slider.markerPos = rating_start

    # Reset clocks AFTER participant presses a key
    phase_clock.reset()
    next_probe_time = random.uniform(probe_min_isi, probe_max_isi) if current_use_probes else None
    probe_on = False
    probe_onset = None
    responded_this_probe = False

    frameN = 0
    while phase_clock.getTime() < dur:
        t_in_phase = phase_clock.getTime()
        t_left = max(0.0, dur - t_in_phase)

        # Handle events
        keys = event.getKeys()
        if 'escape' in keys:
            win.close()
            core.quit()

        # PROBE LOGIC
        if current_use_probes:
            # Turn on a probe?
            if not probe_on and (t_in_phase >= next_probe_time):
                probe_on = True
                probe_onset = phase_clock.getTime()
                responded_this_probe = False

            # Draw probe for brief duration
            if probe_on:
                probe_dot.draw()
                # check response
                if 'space' in keys and not responded_this_probe:
                    rt = phase_clock.getTime() - probe_onset
                    with open(probe_out, 'a', newline='', encoding='utf-8') as f:
                        w = csv.writer(f)
                        w.writerow([participant, clock_global.getTime()-global_start, module, phase, label, 'hit', f'{rt:.4f}'])
                    responded_this_probe = True

                # turn off after duration
                if (phase_clock.getTime() - probe_onset) >= probe_duration:
                    # if no response, log a miss
                    if not responded_this_probe:
                        with open(probe_out, 'a', newline='', encoding='utf-8') as f:
                            w = csv.writer(f)
                            w.writerow([participant, clock_global.getTime()-global_start, module, phase, label, 'miss', ''])
                    probe_on = False
                    next_probe_time = t_in_phase + random.uniform(probe_min_isi, probe_max_isi)

        # DRAW MAIN UI
        draw_frame(module, phase, label, t_in_phase, t_left)

        # Flip
        win.flip()

        # Save rating
        if (frameN % save_every_n_frames) == 0:
            rating_val = slider.markerPos if slider.markerPos is not None else rating_start
            with open(rating_out, 'a', newline='', encoding='utf-8') as f:
                w = csv.writer(f)
                w.writerow([participant, clock_global.getTime()-global_start, module, phase, label, f'{t_in_phase:.4f}', f'{float(rating_val):.3f}'])

        frameN += 1


# END
show_message("Session complete.\n\nThank you!", wait_key=False, secs=3.0)
win.close()
core.quit()
