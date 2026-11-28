"""Keep new metric products separate from immutable input and old analysis."""

from pathlib import Path
import uuid


def new_analysis_directory(kind, output_dir=None):
    destination = (
        Path(output_dir)
        if output_dir is not None
        else (
            Path(__file__).resolve().parents[3]
            / "analysis_outputs"
            / (kind + "_metrics_v2_" + uuid.uuid4().hex)
        )
    )
    destination.mkdir(parents=True, exist_ok=False)
    return destination
