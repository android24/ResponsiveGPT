"""Source time and source frames are distinct from a list/decision position."""

from dataclasses import dataclass
from .metric_observation import finite, get, physical_risk_state


@dataclass(frozen=True)
class EvaluationClock:
    frames: tuple
    times: tuple
    frame_rate_hz: float | None
    status: str

    @classmethod
    def from_metrics(cls, metrics, *, frame_rate_hz=None):
        frames = tuple(get(m, "frame_index") for m in metrics)
        raw_times = tuple(get(m, "source_time_s") for m in metrics)
        if any(
            get(m, "frame_rate_hz") is not None
            and (not finite(get(m, "frame_rate_hz")) or get(m, "frame_rate_hz") <= 0)
            for m in metrics
        ):
            return cls(frames, raw_times, None, "invalid")
        rates = {
            float(get(m, "frame_rate_hz"))
            for m in metrics
            if finite(get(m, "frame_rate_hz")) and get(m, "frame_rate_hz") > 0
        }
        if frame_rate_hz is not None:
            if not finite(frame_rate_hz) or frame_rate_hz <= 0:
                return cls(frames, raw_times, None, "invalid")
            rates.add(float(frame_rate_hz))
        if len(rates) > 1:
            return cls(frames, raw_times, None, "invalid")
        fps = next(iter(rates), None)
        known_frames = all(type(f) is int and f >= 0 for f in frames)
        known_times = all(finite(t) and t >= 0 for t in raw_times)
        if (known_frames and any(b <= a for a, b in zip(frames, frames[1:]))) or (
            known_times and any(b <= a for a, b in zip(raw_times, raw_times[1:]))
        ):
            return cls(frames, raw_times, fps, "invalid")
        # A partially specified invalid clock is not repaired with row numbers.
        if any(f is not None for f in frames) and not known_frames:
            return cls(frames, raw_times, fps, "invalid")
        if any(t is not None for t in raw_times) and not known_times:
            return cls(frames, raw_times, fps, "invalid")
        times = raw_times
        if not known_times and fps is not None and known_frames:
            times = tuple(f / fps for f in frames)
            known_times = True
        if (
            fps
            and known_frames
            and known_times
            and any(
                abs((times[i] - times[0]) - (frames[i] - frames[0]) / fps) > 1e-6
                for i in range(len(frames))
            )
        ):
            return cls(frames, times, fps, "invalid")
        return cls(
            frames if known_frames else tuple(None for _ in metrics),
            times if known_times else tuple(None for _ in metrics),
            fps,
            "observed" if known_frames or known_times else "unknown",
        )

    def difference(self, start, end):
        if self.status == "invalid":
            return None, None
        frames = (
            self.frames[end] - self.frames[start]
            if self.frames[start] is not None and self.frames[end] is not None
            else None
        )
        seconds = (
            self.times[end] - self.times[start]
            if self.times[start] is not None and self.times[end] is not None
            else None
        )
        return frames, seconds


def future_window(
    metrics, start, *, horizon_frames=10, time_horizon_s=None, frame_rate_hz=None
):
    clock = EvaluationClock.from_metrics(metrics, frame_rate_hz=frame_rate_hz)
    if not 0 <= start < len(metrics) or clock.status == "invalid":
        return {
            "value": None,
            "status": "invalid",
            "indices": [],
            "clock": clock.status,
        }
    if time_horizon_s is not None:
        if not finite(time_horizon_s) or time_horizon_s <= 0:
            return {
                "value": None,
                "status": "invalid",
                "indices": [],
                "clock": clock.status,
            }
        if clock.times[start] is None or clock.frame_rate_hz is None:
            return {
                "value": None,
                "status": "unknown",
                "indices": [],
                "clock": "unknown_sampling_rate",
            }
        axis = clock.times
        origin = axis[start]
        end = origin + time_horizon_s
        spacing = 1 / clock.frame_rate_hz
    else:
        if type(horizon_frames) is not int or horizon_frames <= 0:
            return {
                "value": None,
                "status": "invalid",
                "indices": [],
                "clock": clock.status,
            }
        if clock.frames[start] is None:
            return {
                "value": None,
                "status": "unknown",
                "indices": [],
                "clock": "unknown_source_frames",
            }
        axis = clock.frames
        origin = axis[start]
        end = origin + horizon_frames
        spacing = 1
    indices = [
        i
        for i in range(start + 1, len(metrics))
        if axis[i] is not None and origin < axis[i] <= end + 1e-8
    ]
    states = [physical_risk_state(metrics[i]) for i in indices]
    complete = (
        bool(indices)
        and abs(axis[indices[-1]] - end) <= 1e-6
        and abs(axis[indices[0]] - origin - spacing) <= 1e-6
    )
    complete = complete and all(
        abs(axis[b] - axis[a] - spacing) <= 1e-6 for a, b in zip(indices, indices[1:])
    )
    if any(v is True for v in states):
        value, status = True, "observed"
    elif not complete:
        value, status = None, "censored"
    elif any(v is None for v in states):
        value, status = None, "unknown"
    else:
        value, status = False, "observed"
    return {
        "value": value,
        "status": status,
        "indices": indices,
        "clock": clock.status,
        "complete": complete,
        "start_exclusive": origin,
        "end_inclusive": end,
    }
