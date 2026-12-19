"""Chart a measure.ps1 CSV: CPU and RAM over time, as two panels sharing the time axis.

usage: .\\measure.ps1 60 -Csv usage.csv ; python tools/plot_usage.py usage.csv docs/usage.png
"""
import csv, sys
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

SURFACE, INK, INK2, GRID, SERIES = '#ffffff', '#191919', '#666666', '#e6e6e6', '#257de0'

rows = list(csv.DictReader(open(sys.argv[1], encoding='utf-8-sig')))
t = [int(r['Second']) for r in rows]
cpu = [float(r['CpuPc']) for r in rows]
ram = [float(r['WorkingMB']) for r in rows]
avg_cpu, peak_cpu, avg_ram = sum(cpu) / len(cpu), max(cpu), sum(ram) / len(ram)

plt.rcParams.update({'font.family': 'Segoe UI', 'font.size': 10.5, 'text.color': INK,
                     'axes.labelcolor': INK2, 'xtick.color': INK2, 'ytick.color': INK2})
fig, (a1, a2) = plt.subplots(2, 1, figsize=(8, 4.6), sharex=True, facecolor=SURFACE,
                             gridspec_kw={'hspace': 0.55})
for ax in (a1, a2):
    ax.set_facecolor(SURFACE)
    for side in ('top', 'right', 'left'):
        ax.spines[side].set_visible(False)
    ax.spines['bottom'].set_color('#bdbdbd')
    ax.grid(axis='y', color=GRID, lw=0.8)
    ax.tick_params(length=0)
    ax.set_axisbelow(True)

a1.plot(t, cpu, color=SERIES, lw=2, solid_capstyle='round')
a1.set_ylim(0, max(2.0, peak_cpu * 1.25))
a1.yaxis.set_major_formatter(lambda v, _: f'{v:.1f}%')
a1.set_title(f'CPU, share of the whole PC: {avg_cpu:.2f}% on average, {peak_cpu:.2f}% at peak',
             loc='left', fontsize=11.5, fontweight='semibold', color=INK, pad=8)

a2.plot(t, ram, color=SERIES, lw=2, solid_capstyle='round')
a2.set_ylim(0, max(ram) * 1.3)
a2.yaxis.set_major_formatter(lambda v, _: f'{v:.0f} MB')
flat = max(ram) - min(ram) < 3
a2.set_title(f'Memory in use: {avg_ram:.0f} MB, flat the whole time' if flat else
             f'Memory in use: {min(ram):.0f} to {max(ram):.0f} MB',
             loc='left', fontsize=11.5, fontweight='semibold', color=INK, pad=8)
a2.set_xlabel('seconds', labelpad=4)
a2.set_xlim(t[0], t[-1])

fig.savefig(sys.argv[2], dpi=150, bbox_inches='tight', facecolor=SURFACE)
print(f'{sys.argv[2]}: cpu avg {avg_cpu:.2f}% peak {peak_cpu:.2f}%, ram avg {avg_ram:.0f} MB, max {max(ram):.0f} MB')
