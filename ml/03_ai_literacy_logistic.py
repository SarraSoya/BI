"""Modèle 3 — Compétences IA avec régression logistique multiclasse.

La cible AILiteracyScore est transformée en faible (1–2), moyenne (3) ou élevée
(4–5). X contient le profil académique, l'année et la fréquence d'utilisation.
La régression logistique estime une probabilité pour chaque classe à partir
d'une combinaison pondérée des variables ; elle constitue un modèle simple et
interprétable. L'âge et la fréquence sont standardisés après imputation.

Le choix de C est fait par validation croisée sur l'entraînement. Accuracy,
précision, rappel et surtout F1 macro sont évalués sur le test. Les réponses
sont autodéclarées et les coefficients/associations ne sont pas causaux.
"""

from sklearn.linear_model import LogisticRegression

from utils_ml import CLASS_NAMES_3, USAGE_FEATURES, ExperimentConfig, run_experiment


CONFIG = ExperimentConfig(
    slug="03_ai_literacy_logistic",
    title="Compétences IA — Régression logistique",
    target="AILiteracyScore",
    algorithm="LogisticRegression",
    features=USAGE_FEATURES,
    # La fréquence 1–5 est un niveau ordinal : l'encoder par niveau évite
    # d'imposer à la régression un effet strictement linéaire entre deux niveaux.
    numeric_features=["Age"],
    categorical_features=[c for c in USAGE_FEATURES if c != "Age"],
    estimator_factory=lambda: LogisticRegression(
        max_iter=1500, random_state=42, class_weight="balanced", solver="lbfgs"
    ),
    param_grid={"modele__C": [0.2, 1.0, 5.0]},
    class_names=CLASS_NAMES_3,
    scale_numeric=True,
    add_missing_indicators=False,
    group_rare_categories=False,
    robust_numeric_scaling=False,
)


def main():
    return run_experiment(CONFIG)


if __name__ == "__main__":
    main()
