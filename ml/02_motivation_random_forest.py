"""Modèle 2 — Motivation académique avec Random Forest.

Le modèle prédit MotivationScore regroupé en trois niveaux (faible, moyen,
élevé) chez les utilisateurs de ChatGPT. Les variables X décrivent le profil
académique, l'année et la fréquence d'utilisation. Une forêt aléatoire combine
plusieurs arbres entraînés sur des échantillons et sous-ensembles de variables
différents ; le vote agrégé est plus stable qu'un arbre isolé.

Le pipeline évite les fuites, impute, encode, valide les hyperparamètres sur les
données d'entraînement et évalue le test avec une baseline naïve. Une bonne
prédiction ne prouve pas que ChatGPT cause une variation de motivation.
"""

from sklearn.ensemble import RandomForestClassifier

from utils_ml import CLASS_NAMES_3, USAGE_FEATURES, ExperimentConfig, run_experiment


CONFIG = ExperimentConfig(
    slug="02_motivation_random_forest",
    title="Motivation académique — Random Forest",
    target="MotivationScore",
    algorithm="RandomForestClassifier",
    features=USAGE_FEATURES,
    numeric_features=["Age", "UsageFrequency"],
    categorical_features=[c for c in USAGE_FEATURES if c not in {"Age", "UsageFrequency"}],
    estimator_factory=lambda: RandomForestClassifier(
        random_state=42, n_jobs=1, class_weight="balanced_subsample"
    ),
    param_grid={
        "modele__n_estimators": [180],
        "modele__max_depth": [10, None],
        "modele__min_samples_leaf": [2, 8],
        "modele__max_features": ["sqrt"],
    },
    class_names=CLASS_NAMES_3,
)


def main():
    return run_experiment(CONFIG)


if __name__ == "__main__":
    main()
