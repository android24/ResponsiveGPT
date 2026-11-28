import json
import os
import shutil
from copy import deepcopy
from pathlib import Path
from .atomic_io import atomic_json


def validate_profile(profile):
    if not isinstance(profile,dict) or not profile:
        raise ValueError('Profile must be a nonempty object')
    if profile.get('profile_schema_version') not in (None,'legacy_profile_v1'):
        raise ValueError('Unsupported profile schema; explicit migration required')
    for key in ('global','longitudinal','lateral','interaction','scenario_bias','temporal'):
        if key in profile and not isinstance(profile[key],dict):raise ValueError('Invalid profile section: '+key)
    # Strict JSON encoding also rejects nonfinite values at any nesting depth.
    json.dumps(profile,allow_nan=False)
    return profile


def migrate_profile_json(source,target):
    source,target=Path(source),Path(target)
    if target.exists() or source.resolve()==target.resolve():raise FileExistsError('Migration requires a new target')
    value=validate_profile(json.loads(source.read_text(encoding='utf-8')))
    atomic_json(target,value)
    return target


def default_profile():
    return {
        "driver_type": "均衡",
        "global": {
            "risk_sensitivity": 0.5,
            "safety_weight": 0.6,
            "efficiency_weight": 0.4
        },
        "longitudinal": {
            "preferred_time_headway": 2.0,
            "min_time_headway": 1.2,
            "brake_aggressiveness": 0.5,
            "acceleration_aggressiveness": 0.5
        },
        "lateral": {
            "lane_change_aggressiveness": 0.5,
            "min_gap_acceptance": 1.5,
            "cut_in_tolerance": 0.5
        },
        "interaction": {
            "vehicle_vehicle_assertiveness": 0.5,
            "vehicle_cyclist_yield_bias": 0.7,
            "vehicle_pedestrian_yield_bias": 0.9
        },
        "scenario_bias": {},
        "temporal": {
            "risk_memory_decay": 0.9,
            "recent_violation_penalty": 0.2
        }
    }


class JsonProfileRepository:
    """
    支持：
    - template profile（data/profiles/*.json）
    - runtime profile（runs/.../runtime_profile.json）
    """

    def __init__(
        self,
        template_path: str,
        runtime_path: str = None,
        auto_init: bool = True,
        read_only: bool = False,
    ):
        self.template_path = template_path
        self.runtime_path = runtime_path or template_path
        self.read_only = read_only

        if auto_init and not read_only:
            self._init_runtime_profile()
        elif read_only and not os.path.isfile(self.runtime_path):
            raise FileNotFoundError('Read-only profile cannot initialize missing state')

    def _init_runtime_profile(self):
        """
        如果 runtime 不存在，则从 template 复制
        """
        if not os.path.exists(self.runtime_path):
            os.makedirs(os.path.dirname(self.runtime_path), exist_ok=True)

            if os.path.exists(self.template_path):
                with open(self.template_path,encoding='utf-8') as stream:
                    atomic_json(self.runtime_path,validate_profile(json.load(stream)))
            else:
                atomic_json(self.runtime_path,default_profile())

    def load(self) -> dict:
        """
        加载 runtime profile
        """
        if not os.path.exists(self.runtime_path):
            raise FileNotFoundError('Runtime profile missing; explicit initialization required')

        with open(self.runtime_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        return self._normalize_profile(data)

    def save(self, profile: dict) -> None:
        """
        只写 runtime profile
        """
        if self.read_only:
            raise PermissionError('Frozen evaluation profile is read-only')
        atomic_json(self.runtime_path,validate_profile(profile))

    def reset(self):
        """
        重新从 template 初始化 runtime（用于多次实验）
        """
        if os.path.exists(self.template_path):
            with open(self.template_path,encoding='utf-8') as stream:
                self.save(validate_profile(json.load(stream)))

    def get_template(self) -> dict:
        """
        读取原始模板（不带学习）
        """
        if not os.path.exists(self.template_path):
            return default_profile()

        with open(self.template_path, "r", encoding="utf-8") as f:
            return self._normalize_profile(json.load(f))

    def _normalize_profile(self, data):
        validate_profile(data)
        
        """
        兼容旧格式（只有 risk_sensitivity 等）
        """
        if "global" in data:
            return data

        return {
            "driver_type": data.get("driver_type", "均衡"),
            "global": {
                "risk_sensitivity": float(data.get("risk_sensitivity", 0.5)),
                "safety_weight": float(data.get("safety_weight", 0.6)),
                "efficiency_weight": float(data.get("efficiency_weight", 0.4)),
            },
            "longitudinal": data.get("longitudinal", {}),
            "lateral": data.get("lateral", {}),
            "interaction": data.get("interaction", {}),
            "scenario_bias": data.get("scenario_bias", {}),
            "temporal": data.get("temporal", {}),
        }
