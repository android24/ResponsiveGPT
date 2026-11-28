import csv
import math
from typing import Dict, Iterator, List, Optional

from ...domain.models import SceneState
from .base_sequence_adapter import BaseSequenceAdapter
from .traffic_observation import traffic_observation


def _to_float(v, default=None):
    if v is None or v == "":
        return default
    try:
        return float(v)
    except Exception:
        return default


def _to_int(v, default=None):
    if v is None or v == "":
        return default
    try:
        return int(float(v))
    except Exception:
        return default


def _to_bool(v):
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ["true", "1", "yes"]


class RoundClipSequenceAdapter(BaseSequenceAdapter):
    """
    读取单个 rounD clip CSV，并按 frame 逐帧产出 SceneState。
    每帧选择一个最关键交互对象：
      1) 优先 primary actor 且非 ego
      2) 否则选 distance_to_ego 最小的非 ego 对象

    重要：
    rounD clip 的每一行非 ego 对象通常已经包含 ego 镜像字段：
      ego_xCenter, ego_yCenter, ego_xVelocity, ego_yVelocity
    因此不需要像 highD 那样合并 ego / other 两行。
    """

    def __init__(self, clip_csv_path: str):
        self.clip_csv_path = clip_csv_path

    def _load_rows(self) -> List[dict]:
        with open(self.clip_csv_path, "r", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def _group_by_frame(self, rows: List[dict]) -> Dict[int, List[dict]]:
        out: Dict[int, List[dict]] = {}
        for row in rows:
            frame = _to_int(row.get("frame"))
            if frame is None:
                continue
            out.setdefault(frame, []).append(row)
        return out

    def _pick_target_row(self, frame_rows: List[dict]) -> Optional[dict]:
        non_ego = [r for r in frame_rows if not _to_bool(r.get("is_ego"))]
        if not non_ego:
            return None

        primary = [
            r for r in non_ego
            if _to_bool(r.get("is_primary_actor"))
        ]
        if primary:
            primary.sort(key=lambda r: _to_float(r.get("distance_to_ego"), 1e18))
            return primary[0]

        non_ego.sort(key=lambda r: _to_float(r.get("distance_to_ego"), 1e18))
        return non_ego[0]
    
    def validate_schema(self):
        from .schema_validation import require_fields

        require_fields(
            self.clip_csv_path,
            [
                "frame",
                "is_ego",
                "xCenter",
                "yCenter",
                "xVelocity",
                "yVelocity",
                "ego_xCenter",
                "ego_yCenter",
                "ego_xVelocity",
                "ego_yVelocity",
                "distance_to_ego",
            ],
            context="rounD clip",
        )

    def iter_scenes(self) -> Iterator[SceneState]:
        rows = self._load_rows()
        grouped = self._group_by_frame(rows)

        for frame in sorted(grouped.keys()):
            frame_rows = grouped[frame]
            target = self._pick_target_row(frame_rows)
            if target is None:
                continue

            pair_type = target.get("pair_type", "")
            pair_type_l = str(pair_type).lower()
            vrus_present = (
                "pedestrian" in pair_type_l
                or "cyclist" in pair_type_l
                or "bicycle" in pair_type_l
            )

            ego_x = _to_float(target.get("ego_xCenter"))
            ego_y = _to_float(target.get("ego_yCenter"))
            other_x = _to_float(target.get("xCenter"))
            other_y = _to_float(target.get("yCenter"))

            ego_vx = _to_float(target.get("ego_xVelocity"))
            ego_vy = _to_float(target.get("ego_yVelocity"))
            other_vx = _to_float(target.get("xVelocity"))
            other_vy = _to_float(target.get("yVelocity"))

            observation = traffic_observation(
                frame_rows, next((r for r in frame_rows if _to_bool(r.get("is_ego"))), None),
                mirrored_row=target,
            )
            ego_x, ego_y = observation["ego"]["x"], observation["ego"]["y"]
            ego_vx, ego_vy = observation["ego"]["vx"], observation["ego"]["vy"]
            # Fixed clip padding may extend beyond the ego track's actual visibility.
            # No observed ego/target means no valid decision frame, never zero-valued kinematics.
            if any(v is None or not math.isfinite(v) for v in
                   (ego_x, ego_y, ego_vx, ego_vy, other_x, other_y, other_vx, other_vy)):
                continue

            yield SceneState(
                scene_type="rounD",
                ego_speed_mps=math.hypot(ego_vx, ego_vy),
                headway_m=_to_float(target.get("distance_to_ego"), 0.0),
                lane_change=False,

                # 环岛场景，不依赖红绿灯
                dist_to_intersection_m=0.0,
                traffic_light="none",
                vrus_present=vrus_present,

                lead_speed_mps=None,
                rel_speed_mps=_to_float(target.get("rel_speed_to_ego")),

                ego_x=ego_x,
                ego_y=ego_y,
                other_x=other_x,
                other_y=other_y,

                ego_vx=ego_vx,
                ego_vy=ego_vy,
                other_vx=other_vx,
                other_vy=other_vy,

                event_type=pair_type,
                frame_index=_to_int(target.get("frame")),
                source_time_s=_to_float(target.get('source_time_s',target.get('timestamp_s'))),
                frame_rate_hz=_to_float(target.get('frame_rate_hz')),
                duration_s=None,

                min_ttc_raw=_to_float(target.get("event_min_ttc")),
                min_thw_raw=None,
                min_dhw_raw=_to_float(target.get("event_min_distance")),
                traffic_observation=observation,
            )

    def sequence_metadata(self) -> dict:
        rows = self._load_rows()
        if not rows:
            return {}

        r = rows[0]
        return {
            "clip_csv_path": self.clip_csv_path,
            "recordingId": _to_int(r.get("recordingId")),
            "event_id": r.get("event_id"),
            "egoTrackId": _to_int(r.get("egoTrackId")),
            "pair_type": r.get("pair_type"),
            "event_peak_frame": _to_int(r.get("event_peak_frame")),
            "event_start_frame": _to_int(r.get("event_start_frame")),
            "event_end_frame": _to_int(r.get("event_end_frame")),
            "event_min_ttc": _to_float(r.get("event_min_ttc")),
            "event_min_dcpa": _to_float(r.get("event_min_dcpa")),
            "event_min_distance": _to_float(r.get("event_min_distance")),
            "risk_score_peak": _to_float(r.get("risk_score_peak")),
        }
