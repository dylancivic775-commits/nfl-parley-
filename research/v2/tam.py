"""Tilted analog weights (copied from the coordinator's scratch prototype; used only for the game-script weighting
of the baseline comparison). Gaussian kernel in (spread S, total T) over prior games, exponentially tilted so weighted
mean favourite/dog scores equal the market expectations."""
import numpy as np


def tam_weights(trS, trT, trF, trD, S, T, hS, hT, tilt=True):
    w = np.exp(-0.5 * ((trS - S) / hS) ** 2 - 0.5 * ((trT - T) / hT) ** 2)
    w /= w.sum()
    if not tilt:
        return w
    mf, md = (T + S) / 2, (T - S) / 2
    a = b = 0.0
    F = trF - mf
    D = trD - md
    e = w
    for _ in range(50):
        e = w * np.exp(np.clip(a * F + b * D, -50, 50))
        e /= e.sum()
        g = np.array([(e * F).sum(), (e * D).sum()])
        if np.abs(g).max() < 1e-6:
            break
        cF = (e * F * F).sum() - (e * F).sum() ** 2
        cD = (e * D * D).sum() - (e * D).sum() ** 2
        cFD = (e * F * D).sum() - (e * F).sum() * (e * D).sum()
        H = np.array([[cF, cFD], [cFD, cD]]) + 1e-9 * np.eye(2)
        step = np.linalg.solve(H, g)
        a -= step[0]
        b -= step[1]
    return e
