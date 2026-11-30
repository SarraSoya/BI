"""Modèle 4 — Pensée critique avec SVM linéaire calibré.

La cible CriticalThinkingScore devient faible (1–2), moyenne (3) ou élevée
(4–5). Les prédicteurs sont le profil académique, l'année et la fréquence.
Après encodage, le jeu contient beaucoup de colonnes creuses et près de 30 000
observations : LinearSVC est donc préférable à un SVC RBF, dont le coût croît
fortement avec le nombre d'observations. Il recherche des hyperplans séparant
au mieux les classes, avec standardisation des variables numériques.

Après sélection de C par validation croisée, une calibration sigmoid à trois
plis, exclusivement sur l'entraînement, fournit des probabilités. Le F1 macro
et les rappels par classe sont prioritaires. Ces prédictions autodéclarées ne
permettent pas une conclusion causale.
"""

from sklearn.svm import LinearSVC

from utils_ml import CLASS_NAMES_3, USAGE_FEATURES, ExperimentConfig, run_experiment


CONFIG = ExperimentConfig(
    slug="04_pensee_critique_svm",
    title="Pensée critique — SVM linéaire calibré",
    target="CriticalThinkingScore",
    algorithm="LinearSVC + CalibratedClassifierCV",
    features=USAGE_FEATURES,
    numeric_features=["Age", "UsageFrequency"],
    categorical_features=[c for c in USAGE_FEATURES if c not in {"Age", "UsageFrequency"}],
    estimator_factory=lambda: LinearSVC(
        random_state=42, class_weight="balanced", max_iter=5000, dual="auto"
    ),
    param_grid={"modele__C": [0.1, 0.5, 1.0]},
    class_names=CLASS_NAMES_3,
    scale_numeric=True,
    calibrate_linear_svm=True,
    # La validation croisée a montré que conserver les catégories détaillées
    # et l'échelle standard convient mieux à la frontière linéaire de ce modèle.
    add_missing_indicators=False,
    group_rare_categories=False,
    robust_numeric_scaling=False,
)


def main():
    return run_experiment(CONFIG)


if __name__ == "__main__":
    main()
