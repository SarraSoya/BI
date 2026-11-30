"""Exécute les quatre expériences et construit le tableau de comparaison."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from utils_ml import save_comparison


SCRIPT_NAMES = [
    "01_performance_xgboost.py",
    "02_motivation_random_forest.py",
    "03_ai_literacy_logistic.py",
    "04_pensee_critique_svm.py",
]


def load_script(path: Path):
    """Charge un script numéroté sans imposer un nom de module Python invalide."""

    module_name = f"experience_{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Impossible de charger {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> None:
    ml_dir = Path(__file__).resolve().parent
    all_metrics = []
    for script_name in SCRIPT_NAMES:
        module = load_script(ml_dir / script_name)
        all_metrics.append(module.main())
    comparison_path = save_comparison(all_metrics)
    print(f"\nComparaison sauvegardée dans : {comparison_path}")


if __name__ == "__main__":
    main()
