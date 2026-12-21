"""Synthesize soft kitten meows (no recordings needed).

A meow is a voiced sound whose pitch rises and falls while the mouth opens ("m"), widens ("ee/a")
and rounds off ("ow"). We build a harmonic voice source that follows a pitch contour, pass it through
three moving formant resonators that follow the mouth shape, shape it with a soft envelope and add a
touch of breath and room.

usage: python tools/make_sounds.py assets/sounds
"""
import os, sys
import numpy as np
from scipy.signal import lfilter, butter
from scipy.io import wavfile

SR = 44100
rng = np.random.default_rng(7)


def track(points, n):
    """Piecewise-linear contour from (time_fraction, value) points, smoothed."""
    t = np.linspace(0, 1, n)
    xs, ys = zip(*points)
    v = np.interp(t, xs, ys)
    k = max(1, n // 60)
    return np.convolve(np.pad(v, k, mode='edge'), np.ones(2 * k + 1) / (2 * k + 1), mode='valid')[:n]


def smooth_noise(n, cutoff_hz):
    b, a = butter(2, cutoff_hz / (SR / 2))
    x = lfilter(b, a, rng.standard_normal(n))
    return x / (np.abs(x).max() + 1e-9)


def resonate(x, freqs, bws, block=128):
    """Time-varying 2-pole band-pass (constant 0 dB peak) following freqs/bws per sample."""
    y = np.zeros_like(x)
    zi = np.zeros(2)
    for i in range(0, len(x), block):
        f = freqs[i]; bw = bws[i]
        w0 = 2 * np.pi * f / SR
        q = max(0.5, f / bw)
        alpha = np.sin(w0) / (2 * q)
        b = np.array([alpha, 0, -alpha]); a = np.array([1 + alpha, -2 * np.cos(w0), 1 - alpha])
        b /= a[0]; a /= a[0]
        y[i:i + block], zi = lfilter(b, a, x[i:i + block], zi=zi)
    return y


def meow(dur, f0, f1, f2, f3, open_, rough=0.0, trill=0.0, breath=0.04, tilt=1.25):
    n = int(SR * dur)
    F0 = track(f0, n)
    # natural pitch wobble: slow drift + slight vibrato + jitter
    F0 = F0 * (1 + 0.012 * smooth_noise(n, 4) + 0.006 * np.sin(2 * np.pi * 7 * np.arange(n) / SR)
               + 0.003 * smooth_noise(n, 80))
    phase = 2 * np.pi * np.cumsum(F0) / SR
    src = np.zeros(n)
    kmax = int(15000 / F0.min())
    for k in range(1, kmax + 1):
        alive = (k * F0 < 15000).astype(float)
        src += alive * np.sin(k * phase + rng.uniform(0, 0.3)) / k ** tilt
    if rough:   # a little growl: sub-harmonic and amplitude flutter
        src *= 1 + rough * np.sin(phase / 2)
        src *= 1 + rough * 0.6 * smooth_noise(n, 60)
    if trill:   # rolled "rrr"
        src *= 1 - trill * 0.5 * (1 + np.sin(2 * np.pi * 26 * np.arange(n) / SR))
    src += breath * smooth_noise(n, 6000) * (0.4 + track(open_, n))

    O = track(open_, n)
    out = (resonate(src, track(f1, n), 90 + 140 * O) * (0.35 + 0.65 * O)
           + resonate(src, track(f2, n), 140 + 120 * O) * (0.15 + 0.55 * O)
           + resonate(src, track(f3, n), 260 + 0 * O) * (0.05 + 0.25 * O))
    # nasal "m" at the start: a muffled low hum that hands over to the open mouth
    b, a = butter(2, 700 / (SR / 2))
    out += lfilter(b, a, src) * 0.35 * (1 - O)

    # soft envelope
    t = np.arange(n) / SR
    att, rel = 0.035, min(0.12, dur * 0.35)
    env = np.clip(t / att, 0, 1) ** 1.5 * np.clip((dur - t) / rel, 0, 1) ** 1.2
    out *= env * (0.75 + 0.25 * O)
    out *= track([(0, 0.85), (0.35, 1.0), (1, 0.45)], n)   # loudest early, trailing off like a real meow
    return out


def room(x):
    """Tiny room so it doesn't sound like it's inside your ear."""
    ir_n = int(SR * 0.09)
    ir = rng.standard_normal(ir_n) * np.exp(-np.arange(ir_n) / (SR * 0.018))
    b, a = butter(1, 3500 / (SR / 2))
    ir = lfilter(b, a, ir)
    ir /= np.abs(ir).sum()
    wet = np.convolve(x, ir)[:len(x) + ir_n]
    wet = np.pad(wet, (0, len(x) + ir_n - len(wet)))
    dry = np.pad(x, (0, ir_n))
    return dry + 0.35 * wet / (np.abs(wet).max() + 1e-9) * np.abs(x).max()


def finish(x, peak=0.32):
    b, a = butter(2, 7500 / (SR / 2))          # soft: roll off the fizz
    x = lfilter(b, a, x)
    b, a = butter(1, 180 / (SR / 2), 'high')    # no rumble
    x = lfilter(b, a, x)
    x = room(x)
    x = x / (np.abs(x).max() + 1e-9) * peak
    fade = int(SR * 0.01)
    x[:fade] *= np.linspace(0, 1, fade); x[-fade:] *= np.linspace(1, 0, fade)
    pad = np.zeros(int(SR * 0.02))
    return np.concatenate([pad, x, pad])


VOICES = {
    # short, bright kitten "mew"
    'meow_mew': dict(dur=0.36, f0=[(0, 620), (0.25, 900), (0.6, 860), (1, 640)],
                     f1=[(0, 380), (0.3, 1050), (0.7, 900), (1, 650)],
                     f2=[(0, 1700), (0.3, 2300), (0.7, 2000), (1, 1500)],
                     f3=[(0, 3300), (1, 3600)],
                     open_=[(0, 0), (0.22, 1), (0.7, 0.9), (1, 0.35)]),
    # classic "me-ow", a bit longer, rounding off at the end
    'meow_meow': dict(dur=0.62, f0=[(0, 560), (0.3, 820), (0.6, 780), (1, 500)],
                      f1=[(0, 380), (0.25, 1100), (0.6, 950), (1, 600)],
                      f2=[(0, 1800), (0.25, 2300), (0.6, 1600), (1, 1050)],
                      f3=[(0, 3200), (0.5, 3500), (1, 3000)],
                      open_=[(0, 0), (0.2, 1), (0.65, 0.9), (1, 0.25)]),
    # questioning "mrrp?" with a rolled start and rising end
    'meow_mrrp': dict(dur=0.34, f0=[(0, 480), (0.5, 560), (1, 820)],
                      f1=[(0, 420), (0.5, 800), (1, 950)],
                      f2=[(0, 1500), (0.6, 1900), (1, 2200)],
                      f3=[(0, 3100), (1, 3400)],
                      open_=[(0, 0.1), (0.5, 0.6), (1, 0.8)], trill=0.8),
    # tiny high "mi"
    'meow_mi': dict(dur=0.22, f0=[(0, 800), (0.4, 1000), (1, 880)],
                    f1=[(0, 450), (0.4, 900), (1, 700)],
                    f2=[(0, 2100), (0.4, 2600), (1, 2300)],
                    f3=[(0, 3600), (1, 3800)],
                    open_=[(0, 0), (0.35, 1), (1, 0.5)]),
    # grumpy low "mrrow" for when it's pestered or woken up
    'meow_grumpy': dict(dur=0.55, f0=[(0, 360), (0.35, 470), (1, 330)],
                        f1=[(0, 380), (0.35, 850), (1, 550)],
                        f2=[(0, 1300), (0.35, 1700), (1, 950)],
                        f3=[(0, 2900), (1, 2800)],
                        open_=[(0, 0.05), (0.35, 0.8), (1, 0.3)], rough=0.35, trill=0.3, tilt=1.1),
}


def purr(cycles=4, peak=0.5):
    """A seamless purr loop.

    A purr is the larynx buzzing ~25 times a second, on the out-breath and (softer, a little
    higher and breathier) on the in-breath, with a tiny pause at each turn. Every buzz is a short
    thump plus a puff of throat noise shaped by a couple of low resonances.
    """
    # breath plan: (phase, duration)
    plan = []
    for _ in range(cycles):
        plan += [('gap', rng.uniform(0.05, 0.08)), ('out', rng.uniform(1.05, 1.3)),
                 ('gap', rng.uniform(0.04, 0.07)), ('in', rng.uniform(0.75, 0.9))]
    n = int(SR * sum(d for _, d in plan))
    t = np.arange(n) / SR
    breath = np.zeros(n)          # loudness envelope of the breathing
    inhale = np.zeros(n)          # 1 while breathing in
    pulses = []                   # (time, amplitude, is_inhale)
    t0 = 0.0
    for phase, d in plan:
        i0, i1 = int(t0 * SR), int((t0 + d) * SR)
        if phase != 'gap':
            u = np.linspace(0, 1, i1 - i0)
            lvl = 1.0 if phase == 'out' else 0.62
            edge = 0.12 / d
            breath[i0:i1] = lvl * np.clip(u / edge, 0, 1) ** 1.5 * np.clip((1 - u) / (edge * 1.4), 0, 1) ** 1.5 \
                * (1 - 0.15 * u if phase == 'out' else 1)
            inhale[i0:i1] = phase == 'in'
            rate = rng.uniform(24.5, 26.5) if phase == 'out' else rng.uniform(21.5, 23.5)
            tp = t0 + rng.uniform(0, 1 / rate)
            while tp < t0 + d:
                pulses.append((tp, rng.uniform(0.75, 1.0), phase == 'in'))
                tp += (1 / rate) * (1 + rng.normal(0, 0.035))
        t0 += d

    # the buzz: a thump (damped low tone) + a puff of noise for every pulse
    thump_k = np.arange(int(SR * 0.04)) / SR
    thump = np.sin(2 * np.pi * 135 * thump_k) * np.exp(-thump_k / 0.011)
    imp = np.zeros(n); imp_in = np.zeros(n)
    for tp, a, is_in in pulses:
        i = int(tp * SR) % n
        (imp_in if is_in else imp)[i] += a
    def wrapconv(x, k):            # circular convolution so the loop joins without a click
        y = np.convolve(np.concatenate([x[-len(k):], x]), k)[len(k):len(k) + n]
        return y
    low = wrapconv(imp, thump) + 0.55 * wrapconv(imp_in, thump)
    puff_k = np.arange(int(SR * 0.035)) / SR
    puff_env = (1 - np.exp(-puff_k / 0.0015)) * np.exp(-puff_k / 0.008)
    pulse_env = wrapconv(imp + imp_in * 1.2, puff_env)
    pulse_env /= pulse_env.max() + 1e-9
    noise = rng.standard_normal(n)
    throat = (resonate(noise, np.full(n, 260.0), np.full(n, 160.0))
              + 0.6 * resonate(noise, 520 + 180 * inhale, np.full(n, 260.0))
              + 0.25 * resonate(noise, np.full(n, 1100.0), np.full(n, 500.0)))
    throat *= pulse_env * (1 + 0.5 * inhale)
    hiss = smooth_noise(n, 2500) * (0.05 + 0.12 * inhale)          # air through the nose
    x = (low / (np.abs(low).max() + 1e-9) * 0.9 + throat / (np.abs(throat).max() + 1e-9) * 1.05 + hiss) * breath

    # filter three copies and keep the middle one, so the filters' state wraps around too
    x3 = np.concatenate([x, x, x])
    b, a = butter(2, 1600 / (SR / 2)); x3 = lfilter(b, a, x3)
    b, a = butter(2, 70 / (SR / 2), 'high'); x3 = lfilter(b, a, x3)
    x = x3[n:2 * n]
    # a tiny room, also circular
    ir_n = int(SR * 0.06)
    ir = rng.standard_normal(ir_n) * np.exp(-np.arange(ir_n) / (SR * 0.012))
    ir /= np.abs(ir).sum()
    wet = wrapconv(x, ir)
    x = x + 0.25 * wet / (np.abs(wet).max() + 1e-9) * np.abs(x).max()
    return x / (np.abs(x).max() + 1e-9) * peak


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else 'assets/sounds'
    os.makedirs(out, exist_ok=True)
    for name, v in VOICES.items():
        x = finish(meow(**v))
        wavfile.write(os.path.join(out, name + '.wav'), SR, (x * 32767).astype(np.int16))
        print(name, f'{len(x) / SR:.2f}s')
    x = purr()
    wavfile.write(os.path.join(out, 'purr_loop.wav'), SR, (x * 32767).astype(np.int16))
    print('purr_loop', f'{len(x) / SR:.2f}s (loops seamlessly)')


if __name__ == '__main__':
    main()
