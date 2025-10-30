#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
aria_pipeline.py

One-click pipeline for ARIA Thermal Environments:
- Reads ./data/*_ratings.csv
- Generates figures:
    figures/fig_avg_trajectories.png
    figures/fig_after_reaction.png (if ShortPulse heat phases exist)
- Runs statistics:
    stats/stats_reference_effect.csv
    stats/stats_after_reaction_peaks.csv
    stats/stats_exp_k.csv
    stats/stats_report.txt

Usage:
    python aria_pipeline.py [data_dir] [fig_dir] [stats_dir]

Defaults:
    data_dir  = ./data
    fig_dir   = ./figures
    stats_dir = ./stats
"""

import os, sys, glob, warnings
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from scipy import stats
from scipy.optimize import curve_fit

# Optional ANOVA (statsmodels)
try:
    import statsmodels.api as sm
    from statsmodels.stats.anova import AnovaRM
    HAS_SM = True
except Exception:
    HAS_SM = False
    warnings.warn("statsmodels not found. Repeated-measures ANOVA will be skipped.")

# -------------------- I/O helpers --------------------
def load_ratings(data_dir):
    paths = sorted(glob.glob(os.path.join(data_dir, '*_ratings.csv')))
    if not paths:
        raise FileNotFoundError(f'No *_ratings.csv found in {data_dir}')
    frames = []
    for p in paths:
        try:
            df = pd.read_csv(p)
            for c in ['t_in_phase','rating']:
                df[c] = pd.to_numeric(df[c], errors='coerce')
            df = df.dropna(subset=['participant','module','phase','t_in_phase','rating'])
            frames.append(df)
        except Exception as e:
            print(f'Warning: failed to read {p}: {e}')
    if not frames:
        raise RuntimeError('No valid ratings tables loaded.')
    all_df = pd.concat(frames, ignore_index=True)
    return all_df

# -------------------- Resampling --------------------
def resample_by_phase(all_df, bin_sec=5.0, cap=7200):
    out = all_df.copy()
    out.loc[out['t_in_phase'] > cap, 't_in_phase'] = cap
    out['t_bin'] = (out['t_in_phase'] // bin_sec).astype(int)
    grp = out.groupby(['participant','module','phase','t_bin'], as_index=False)['rating'].mean()
    grp['t_sec'] = grp['t_bin'] * bin_sec
    # Average across participants
    avg = grp.groupby(['module','phase','t_sec'], as_index=False)['rating'].mean().rename(columns={'rating':'rating_mean'})
    sem = grp.groupby(['module','phase','t_sec'])['rating'].sem().reset_index().rename(columns={'rating':'rating_sem'})
    avg = avg.merge(sem, on=['module','phase','t_sec'], how='left')
    return avg, grp

def resample_after_offset(all_df, window_pre=60, window_post=120, bin_sec=2.0):
    sp = all_df[all_df['module'].str.contains('ShortPulse', case=False, na=False)].copy()
    mask_heat = sp['phase'].str.contains('Heat', case=False, na=False) & ~sp['phase'].str.contains('Neutral', case=False, na=False)
    sp = sp[mask_heat].copy()
    if sp.empty:
        return pd.DataFrame(), pd.DataFrame()
    ends = sp.groupby(['participant','phase'])['t_in_phase'].max().reset_index().rename(columns={'t_in_phase':'t_end'})
    sp = sp.merge(ends, on=['participant','phase'], how='left')
    sp['aligned_t'] = sp['t_in_phase'] - sp['t_end']
    sp = sp[(sp['aligned_t'] >= -window_pre) & (sp['aligned_t'] <= window_post)]
    sp['t_bin'] = (sp['aligned_t'] / bin_sec).round().astype(int)
    grp = sp.groupby(['participant','phase','t_bin'], as_index=False)['rating'].mean()
    grp['t_sec'] = grp['t_bin'] * bin_sec
    # Average across participants (for plotting)
    avg = grp.groupby(['phase','t_sec'], as_index=False)['rating'].mean().rename(columns={'rating':'rating_mean'})
    return avg, grp

# -------------------- Figures --------------------
def plot_avg_trajectories(avg_df, out_path):
    plt.figure(figsize=(10, 6))
    for (m, ph), ph_df in avg_df.groupby(['module','phase']):
        plt.plot(ph_df['t_sec'], ph_df['rating_mean'], label=f'{m} — {ph}')
    plt.xlabel('Time in phase (s)')
    plt.ylabel('Pleasure rating (0–100)')
    plt.title('Average trajectories by module/phase (5s bins)')
    plt.legend(loc='best', fontsize=8)
    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.close()

def plot_after_reaction(ar_avg, out_path):
    if ar_avg.empty:
        return False
    plt.figure(figsize=(9, 5))
    for ph, ph_df in ar_avg.groupby('phase'):
        plt.plot(ph_df['t_sec'], ph_df['rating_mean'], label=ph)
    plt.axvline(0, linestyle='--')
    plt.xlabel('Time from heat offset (s)')
    plt.ylabel('Pleasure rating (0–100)')
    plt.title('After-reaction aligned to offset (2s bins)')
    plt.legend(loc='best', fontsize=9)
    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.close()
    return True

# -------------------- Stats helpers --------------------
def ttest_paired(a, b):
    a, b = np.asarray(a), np.asarray(b)
    mask = ~np.isnan(a) & ~np.isnan(b)
    if mask.sum() < 3:
        return np.nan, np.nan
    t, p = stats.ttest_rel(a[mask], b[mask])
    return t, p

def extract_reference_early60(res5_grp):
    rs = res5_grp[res5_grp['module'].str.contains('ReferenceShift', case=False, na=False)].copy()
    mask_heatlow = rs['phase'].str.contains('Heat-Low', case=False, na=False)
    rs_hl = rs[mask_heatlow].copy()
    rs_hl = rs_hl[(rs_hl['t_sec'] >= 0) & (rs_hl['t_sec'] < 60)]
    rs_hl['seq'] = np.where(rs_hl['phase'].str.startswith('A'), 'A_Neutral_to_HeatLow', 'B_HeatHigh_to_HeatLow')
    early = rs_hl.groupby(['participant','seq'], as_index=False)['rating'].mean().rename(columns={'rating':'mean0_60'})
    wide = early.pivot(index='participant', columns='seq', values='mean0_60').dropna()
    return wide

def exp_func(t, B, A, k): return B + A * np.exp(-k * t)

def fit_exp_k(res5_grp):
    const = res5_grp[res5_grp['module'].str.contains('Constant', case=False, na=False)].copy()
    keep = const[const['phase'].str.contains('Heat-Low|Heat-High', case=False, na=False)].copy()
    keep = keep[keep['t_sec'] <= 300]
    ks = []
    for pid, sub in keep.groupby('participant'):
        rec = {'participant': pid, 'k_low': np.nan, 'k_high': np.nan}
        for which in ['Heat-Low','Heat-High']:
            s = sub[sub['phase'].str.contains(which, case=False, na=False)]
            if s.empty: 
                continue
            t = s['t_sec'].values
            y = s['rating'].values
            if len(t) < 10: 
                continue
            try:
                B0 = np.median(y[-5:]); A0 = (y[0] - B0); k0 = 0.01
                popt, _ = curve_fit(exp_func, t, y, p0=[B0, A0, k0], maxfev=5000)
                k_est = abs(popt[2])
                if 'High' in which: rec['k_high'] = k_est
                else: rec['k_low'] = k_est
            except Exception:
                pass
        ks.append(rec)
    return pd.DataFrame(ks)

def after_reaction_peaks(ar_grp, post_window=(0,30)):
    ar = ar_grp[(ar_grp['t_sec'] >= post_window[0]) & (ar_grp['t_sec'] <= post_window[1])].copy()
    if ar.empty: 
        return pd.DataFrame()
    peaks = ar.groupby(['participant','phase'])['rating'].max().reset_index().rename(columns={'rating':'peak_post0_30'})
    def parse_min(s):
        for m in [2,4,6]:
            if str(m) in s: return m
        return np.nan
    peaks['duration_min'] = peaks['phase'].apply(parse_min)
    peaks = peaks.dropna(subset=['duration_min'])
    return peaks

# -------------------- Main pipeline --------------------
def main():
    data_dir = sys.argv[1] if len(sys.argv) > 1 else './data'
    fig_dir  = sys.argv[2] if len(sys.argv) > 2 else './figures'
    stats_dir= sys.argv[3] if len(sys.argv) > 3 else './stats'
    os.makedirs(fig_dir, exist_ok=True)
    os.makedirs(stats_dir, exist_ok=True)

    # Load
    raw = load_ratings(data_dir)

    # Figures
    avg5, res5_grp = resample_by_phase(raw, bin_sec=5.0)
    fig1 = os.path.join(fig_dir, 'fig_avg_trajectories.png')
    plot_avg_trajectories(avg5, fig1)

    ar_avg, ar_grp = resample_after_offset(raw, window_pre=60, window_post=120, bin_sec=2.0)
    fig2 = os.path.join(fig_dir, 'fig_after_reaction.png')
    has_ar = plot_after_reaction(ar_avg, fig2)

    # Stats
    report = []
    # Reference effect
    try:
        ref_wide = extract_reference_early60(res5_grp)
        t_ref, p_ref = ttest_paired(ref_wide.get('A_Neutral_to_HeatLow'), ref_wide.get('B_HeatHigh_to_HeatLow'))
        diff_mean = (ref_wide['A_Neutral_to_HeatLow'] - ref_wide['B_HeatHigh_to_HeatLow']).mean()
        ref_wide.reset_index().to_csv(os.path.join(stats_dir, 'stats_reference_effect.csv'), index=False)
        report.append(f"[Reference effect] Early 0–60s (Heat-Low): t={t_ref:.3f}, p={p_ref:.4g}, mean(A-B)={diff_mean:.2f}")
    except Exception as e:
        report.append(f"[Reference effect] Skipped: {e}")

    # After-reaction
    try:
        peaks = after_reaction_peaks(ar_grp, post_window=(0,30))
        peaks.to_csv(os.path.join(stats_dir, 'stats_after_reaction_peaks.csv'), index=False)
        if HAS_SM and not peaks.empty:
            wide = peaks.pivot(index='participant', columns='duration_min', values='peak_post0_30').dropna()
            long = wide.reset_index().melt(id_vars='participant', var_name='duration_min', value_name='peak')
            long['duration_min'] = long['duration_min'].astype(int).astype(str)
            anova = AnovaRM(long, depvar='peak', subject='participant', within=['duration_min']).fit()
            report.append("[After-reaction] Repeated-measures ANOVA on post 0–30s peak:")
            report.append(str(anova))
            # Linear trend
            long['code'] = long['duration_min'].map({'2':'-1','4':'0','6':'1'}).astype(float)
            r, p = stats.pearsonr(long['code'], long['peak'])
            report.append(f"  Linear trend (2→6 min): r={r:.3f}, p={p:.4g}")
        else:
            report.append("[After-reaction] Skipped ANOVA (needs statsmodels and complete data).")
    except Exception as e:
        report.append(f"[After-reaction] Skipped: {e}")

    # Exponential decay k
    try:
        ks = fit_exp_k(res5_grp)
        ks.to_csv(os.path.join(stats_dir, 'stats_exp_k.csv'), index=False)
        if not ks.empty:
            t_k, p_k = ttest_paired(ks['k_high'], ks['k_low'])
            mean_diff_k = (ks['k_high'] - ks['k_low']).mean()
            report.append(f"[Exponential decay] k_high vs k_low: t={t_k:.3f}, p={p_k:.4g}, mean diff={mean_diff_k:.4f}")
        else:
            report.append("[Exponential decay] No k estimates available.")
    except Exception as e:
        report.append(f"[Exponential decay] Skipped: {e}")

    # Save report
    with open(os.path.join(stats_dir, 'stats_report.txt'), 'w', encoding='utf-8') as f:
        f.write("\n".join(report))

    print("\n".join(report))
    print(f"\nFIGURES → {fig_dir}")
    print(f"STATS   → {stats_dir}")
    if has_ar:
        print("Generated: fig_avg_trajectories.png, fig_after_reaction.png")
    else:
        print("Generated: fig_avg_trajectories.png; after-reaction skipped (no ShortPulse heat phases found).")

if __name__ == '__main__':
    main()
