import numpy as np
import pytest

from vra.config import PROFILES, Format
from vra.curve.detect import detect_events, smooth

from vra_helpers import base_decay, make_curve, sigmoid_step

VIDEO = PROFILES[Format.video]
REEL = PROFILES[Format.reel]


def kinds(det, kind):
    return [e for e in det.events if e.kind == kind]


def detect(t, r, fmt=Format.video, rel=None):
    return detect_events(make_curve(t, r, rel), fmt, PROFILES[fmt])


@pytest.mark.parametrize("at", [90.0, 240.0, 470.0])
def test_known_drop_is_found_at_known_place(at):
    t = np.arange(0, 601, 1.0)
    r = base_decay(t) - sigmoid_step(t, at, 0.08, 1.5)
    det = detect(t, r)
    drops = kinds(det, "drop")
    assert len(drops) == 1
    d = drops[0]
    assert d.t_start <= at <= d.t_end
    assert d.t_end - d.t_start < 30
    assert 6.0 < d.loss_pp < 10.0
    assert d.slope_ratio > VIDEO.drop_k
    assert d.window_start == pytest.approx(d.t_start - VIDEO.event_window_pad_s)


@pytest.mark.parametrize("seed", range(25))
def test_noise_alone_is_not_detected(seed):
    rng = np.random.default_rng(seed)
    t = np.arange(0, 601, 1.0)
    r = base_decay(t) + rng.normal(0, 0.01, len(t))
    det = detect(t, r)
    assert kinds(det, "drop") == []
    assert kinds(det, "spike") == []


@pytest.mark.parametrize("seed", range(10))
def test_drop_is_found_through_noise(seed):
    rng = np.random.default_rng(seed)
    t = np.arange(0, 601, 1.0)
    r = base_decay(t) - sigmoid_step(t, 300, 0.07, 2.0) + rng.normal(0, 0.005, len(t))
    drops = kinds(detect(t, r), "drop")
    assert len(drops) == 1
    assert drops[0].t_start <= 300 <= drops[0].t_end


def test_small_drop_below_threshold_is_ignored():
    t = np.arange(0, 601, 1.0)
    r = base_decay(t) - sigmoid_step(t, 300, 0.01, 1.5)  # 1 p.p. < 2 p.p.
    assert kinds(detect(t, r), "drop") == []


def test_youtube_like_sparse_curve_with_ratio_points():
    # 101 points over relative positions, as from elapsedVideoTimeRatio
    duration = 480.0
    t = np.linspace(0, duration, 101)
    r = base_decay(t) - sigmoid_step(t, 200, 0.06, 3.0)
    drops = kinds(detect(t, r), "drop")
    assert len(drops) == 1
    assert drops[0].t_start - 5 <= 200 <= drops[0].t_end + 5


def test_spike_rewatch_detected_and_values_above_one_kept():
    t = np.arange(0, 301, 1.0)
    r = base_decay(t, start=1.05) + 0.06 * np.exp(-(((t - 150) / 4) ** 2))
    det = detect(t, r)
    spikes = kinds(det, "spike")
    assert len(spikes) == 1
    assert spikes[0].t_start <= 150 <= spikes[0].t_end + 1
    assert spikes[0].loss_pp < 0  # gain
    assert det.hook.checkpoints["3s"] > 1.0


def test_plateau_detected_in_flat_section():
    t = np.arange(0, 601, 1.0)
    rate = np.where((t > 200) & (t < 300), 0.0, 0.0006)  # loss per second
    r = 0.9 - np.cumsum(rate)
    plateaus = kinds(detect(t, r), "plateau")
    assert len(plateaus) == 1
    assert plateaus[0].t_start <= 210 and plateaus[0].t_end >= 290
    assert abs(plateaus[0].loss_pp) < 0.5


def test_hook_metrics_and_ending_reported_separately():
    t = np.arange(0, 601, 1.0)
    r = base_decay(t) - sigmoid_step(t, 590, 0.15, 1.0)  # outro drop
    det = detect(t, r)
    assert kinds(det, "drop") == []  # the outro is not a content drop
    ending = kinds(det, "ending")[0]
    assert ending.loss_pp > 10
    assert det.events[0].id == "hook"
    assert set(det.hook.checkpoints) == {"3s", "10s", "30s"}
    assert det.hook.t_end == 30.0
    assert det.hook.checkpoints["10s"] == pytest.approx(float(np.interp(10, t, r)), abs=1e-4)


def test_top_n_limit_keeps_biggest_events():
    t = np.arange(0, 1201, 1.0)
    r = base_decay(t)
    sizes = [0.03, 0.04, 0.05, 0.06, 0.07, 0.08, 0.09, 0.10, 0.11, 0.12]
    for i, size in enumerate(sizes):
        r = r - sigmoid_step(t, 100 + i * 100, size, 1.0)
    drops = kinds(detect(t, r), "drop")
    assert len(drops) == VIDEO.max_events
    assert min(d.loss_pp for d in drops) > 4.0  # the two smallest dropped
    assert [d.id for d in drops] == [f"drop_{i:02d}" for i in range(1, VIDEO.max_events + 1)]


def test_reel_profile_drop_and_hook():
    t = np.arange(0, 30.01, 0.25)
    r = 0.95 - 0.3 * t / 30 - sigmoid_step(t, 12, 0.12, 0.2)
    det = detect(t, r, Format.reel)
    drops = kinds(det, "drop")
    assert len(drops) == 1
    assert drops[0].t_start <= 12 <= drops[0].t_end
    assert set(det.hook.checkpoints) == {"1s", "3s", "50%"}
    assert det.hook.t_end == pytest.approx(min(REEL.hook_max_s, 0.15 * 30))


def test_relative_performance_flags_underperforming_drop():
    t = np.arange(0, 601, 1.0)
    r = base_decay(t) - sigmoid_step(t, 300, 0.08, 1.5)
    rel = np.where((t > 280) & (t < 320), 0.2, 0.6)
    drop = kinds(detect(t, r, rel=rel), "drop")[0]
    assert drop.underperforms is True


def test_smooth_preserves_linear_slope():
    t = np.arange(0, 100, 1.0)
    s, d = smooth(1 - 0.002 * t, 1.0, 7)
    assert np.allclose(d, -0.002, atol=1e-9)
    assert np.allclose(s, 1 - 0.002 * t)


def test_average_retention():
    t = np.arange(0, 101, 1.0)
    det = detect(t, np.full_like(t, 0.5))
    assert det.average_retention == pytest.approx(0.5)
