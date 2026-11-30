"""Modèle 1 — Performance académique avec XGBoost.

Problème métier : estimer l'amélioration déclarée des notes chez un étudiant
utilisant ChatGPT. La cible y est PerformanceScore, regroupée en faible (1–2),
moyenne (3) et élevée (4–5). X contient l'âge, le pays d'étude, le domaine, le
niveau, le mode d'apprentissage, l'année et la fréquence d'utilisation.

XGBoost construit successivement de petits arbres qui corrigent les erreurs des
arbres précédents. Le pipeline impute les données manquantes, encode les
catégories, recherche quelques hyperparamètres sur l'entraînement, puis mesure
accuracy, précision, rappel et F1 macro sur un test jamais utilisé pour choisir
le modèle. Les résultats décrivent des associations déclarées, pas des causes.
"""

from xgboost import XGBClassifier

from utils_ml import CLASS_NAMES_3, USAGE_FEATURES, ExperimentConfig, run_experiment


CONFIG = ExperimentConfig(
    slug="01_performance_xgboost",
    title="Performance académique — XGBoost",
    target="PerformanceScore",
    algorithm="XGBClassifier",
    features=USAGE_FEATURES,
    numeric_features=["Age", "UsageFrequency"],
    categorical_features=[c for c in USAGE_FEATURES if c not in {"Age", "UsageFrequency"}],
    estimator_factory=lambda: XGBClassifier(
        objective="multi:softprob",
        num_class=3,
        eval_metric="mlogloss",
        random_state=42,
        n_jobs=1,
        tree_method="hist",
    ),
    param_grid={
        "modele__n_estimators": [120, 220],
        "modele__max_depth": [3, 5],
        "modele__learning_rate": [0.05],
        "modele__subsample": [0.85],
        "modele__colsample_bytree": [0.85],
    },
    class_names=CLASS_NAMES_3,
    balance_sample_weights=True,
)


def main():
    return run_experiment(CONFIG)


if __name__ == "__main__":
    main()
