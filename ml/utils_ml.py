"""Fonctions communes aux quatre expériences de classification supervisée.

Ce module centralise les opérations répétitives (chargement, validation,
prétraitement, recherche d'hyperparamètres, évaluation et sauvegarde). Les
scripts numérotés restent volontairement explicites et décrivent chacun leur
problème métier.
"""

from __future__ import annotations

import json
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.metrics import (
    ConfusionMatrixDisplay,
    accuracy_score,
    classification_report,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import GridSearchCV, StratifiedKFold, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, RobustScaler, StandardScaler
from sklearn.utils.class_weight import compute_sample_weight


RANDOM_STATE = 42
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_FILES = (
    PROJECT_ROOT / "data" / "enquete_2023_2024_principal.csv",
    PROJECT_ROOT / "data" / "enquete_2024_2025_principal.csv",
)
RESULTS_ROOT = Path(__file__).resolve().parent / "results"

ID_COLUMN = "SourceResponseID"
YEAR_COLUMN = "AcademicYear"
PROFILE_FEATURES = [
    "Age",
    "StudyCountry",
    "StudyFieldCode",
    "StudyLevelCode",
    "LearningModeCode",
    "AcademicYear",
]
USAGE_FEATURES = PROFILE_FEATURES + ["UsageFrequency"]
CLASS_NAMES_3 = ["Faible", "Moyenne", "Élevée"]
SCORE_TO_CLASS = {1: 0, 2: 0, 3: 1, 4: 2, 5: 2}


@dataclass(frozen=True)
class ExperimentConfig:
    """Paramètres lisibles décrivant une expérience ML."""

    slug: str
    title: str
    target: str
    algorithm: str
    features: list[str]
    numeric_features: list[str]
    categorical_features: list[str]
    estimator_factory: Callable[[], BaseEstimator]
    param_grid: dict[str, list[Any]]
    class_names: list[str]
    scale_numeric: bool = False
    calibrate_linear_svm: bool = False
    balance_sample_weights: bool = False
    add_missing_indicators: bool = True
    group_rare_categories: bool = True
    robust_numeric_scaling: bool = True


class RareCategoryGrouper(BaseEstimator, TransformerMixin):
    """Regroupe automatiquement les modalités trop rares dans l'entraînement.

    Le seuil n'est lié à aucun pays ni à aucune valeur du dataset : il est
    calculé avec la racine carrée de l'effectif d'apprentissage. Cela réduit les
    colonnes one-hot presque vides et limite le surapprentissage.
    """

    def fit(self, X: Any, y: Any = None):
        # Toutes les catégories sont converties en texte afin que les codes
        # numériques et les indicateurs de manque aient un type homogène.
        values = np.asarray(X, dtype=object).astype(str)
        if values.ndim != 2:
            raise ValueError("RareCategoryGrouper attend un tableau à deux dimensions.")
        self.n_features_in_ = values.shape[1]
        self.minimum_count_ = max(2, int(np.ceil(np.sqrt(values.shape[0]))))
        self.frequent_values_ = []
        for column_index in range(values.shape[1]):
            counts = pd.Series(values[:, column_index]).value_counts(dropna=False)
            self.frequent_values_.append(set(counts[counts >= self.minimum_count_].index))
        return self

    def transform(self, X: Any) -> np.ndarray:
        values = np.asarray(X, dtype=object).astype(str)
        for column_index, frequent_values in enumerate(self.frequent_values_):
            is_frequent = pd.Series(values[:, column_index]).isin(frequent_values).to_numpy()
            values[~is_frequent, column_index] = "__MODALITE_RARE__"
        return values

    def get_feature_names_out(self, input_features=None) -> np.ndarray:
        if input_features is None:
            return np.asarray(
                [f"x{index}" for index in range(self.n_features_in_)], dtype=object
            )
        return np.asarray(input_features, dtype=object)


def load_harmonized_data() -> pd.DataFrame:
    """Charge et concatène les deux sorties ETL, sans modifier les CSV."""

    missing_files = [str(path) for path in DATA_FILES if not path.exists()]
    if missing_files:
        raise FileNotFoundError(f"Fichiers CSV introuvables : {missing_files}")

    frames = [pd.read_csv(path, low_memory=False) for path in DATA_FILES]
    data = pd.concat(frames, ignore_index=True)

    required_identity = {ID_COLUMN, YEAR_COLUMN}
    missing = required_identity - set(data.columns)
    if missing:
        raise ValueError(f"Colonnes d'identification absentes : {sorted(missing)}")
    if data[ID_COLUMN].isna().any():
        raise ValueError("Des identifiants SourceResponseID sont manquants.")

    duplicate_count = int(data[ID_COLUMN].duplicated().sum())
    if duplicate_count:
        warnings.warn(
            f"{duplicate_count} identifiants dupliqués ont été retirés (première occurrence gardée).",
            stacklevel=2,
        )
        data = data.drop_duplicates(subset=[ID_COLUMN], keep="first").copy()

    return data


def validate_required_columns(data: pd.DataFrame, columns: list[str] | set[str]) -> None:
    """Échoue clairement si une colonne réellement nécessaire est absente."""

    missing = set(columns) - set(data.columns)
    if missing:
        raise ValueError(f"Colonnes nécessaires absentes : {sorted(missing)}")


def scores_to_classes(scores: pd.Series) -> pd.Series:
    """Transforme une échelle Likert 1–5 en classes faible/moyenne/élevée."""

    invalid_values = set(scores.dropna().unique()) - set(SCORE_TO_CLASS)
    if invalid_values:
        raise ValueError(f"Scores hors de l'échelle 1–5 : {sorted(invalid_values)}")
    return scores.map(SCORE_TO_CLASS).astype("int64")


def prepare_experiment_data(
    data: pd.DataFrame, config: ExperimentConfig
) -> tuple[pd.DataFrame, pd.Series, pd.DataFrame]:
    """Filtre la population, construit X/y et conserve les métadonnées."""

    required = set(config.features) | {
        config.target,
        ID_COLUMN,
        YEAR_COLUMN,
        "UsedChatGPT",
    }
    validate_required_columns(data, required)

    # Les modèles concernent uniquement les utilisateurs avec score valide.
    mask = (data["UsedChatGPT"] == 1) & data[config.target].isin(SCORE_TO_CLASS)

    selected = data.loc[mask].copy()
    if selected.empty:
        raise ValueError(f"Aucune observation exploitable pour {config.target}.")

    y = scores_to_classes(selected[config.target])

    if y.isna().any():
        raise ValueError("La cible contient encore des valeurs manquantes après filtrage.")
    if config.target in config.features:
        raise ValueError("Fuite de données : la cible apparaît dans les prédicteurs.")
    X = selected[config.features].copy()
    metadata = selected[[ID_COLUMN, YEAR_COLUMN]].copy()
    return X, y, metadata


def build_preprocessor(config: ExperimentConfig) -> ColumnTransformer:
    """Crée le prétraitement ajusté ensuite uniquement sur l'entraînement."""

    # add_indicator conserve l'information qu'une réponse était absente. Les
    # valeurs d'imputation et l'échelle robuste sont apprises sur le train seul.
    numeric_steps: list[tuple[str, Any]] = [
        (
            "imputation",
            SimpleImputer(
                strategy="median", add_indicator=config.add_missing_indicators
            ),
        )
    ]
    if config.scale_numeric:
        # RobustScaler résiste mieux aux âges atypiques que StandardScaler sans
        # supprimer arbitrairement des répondants ni imposer une borne d'âge.
        scaler = RobustScaler() if config.robust_numeric_scaling else StandardScaler()
        numeric_steps.append(("standardisation", scaler))

    numeric_pipeline = Pipeline(numeric_steps)
    categorical_steps: list[tuple[str, Any]] = [
        (
            "imputation",
            SimpleImputer(
                strategy="most_frequent", add_indicator=config.add_missing_indicators
            ),
        )
    ]
    if config.group_rare_categories:
        categorical_steps.append(("regroupement_modalites_rares", RareCategoryGrouper()))
    categorical_steps.append(
        (
            "encodage",
            OneHotEncoder(handle_unknown="ignore", sparse_output=True),
        )
    )
    categorical_pipeline = Pipeline(categorical_steps)
    return ColumnTransformer(
        [
            ("numerique", numeric_pipeline, config.numeric_features),
            ("categoriel", categorical_pipeline, config.categorical_features),
        ],
        remainder="drop",
    )


def build_pipeline(config: ExperimentConfig) -> Pipeline:
    """Assemble le prétraitement et l'algorithme dans un pipeline unique."""

    return Pipeline(
        [
            ("pretraitement", build_preprocessor(config)),
            ("modele", config.estimator_factory()),
        ]
    )


def _json_value(value: Any) -> Any:
    """Convertit récursivement les types NumPy en valeurs JSON natives."""

    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, np.ndarray)):
        return [_json_value(item) for item in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    if isinstance(value, Path):
        return str(value)
    return value


def compute_metrics(y_true: pd.Series, y_pred: np.ndarray) -> dict[str, Any]:
    """Calcule les métriques communes, dont le rappel et le F1 par classe."""

    labels = sorted(pd.Series(y_true).unique().tolist())
    return {
        "accuracy": accuracy_score(y_true, y_pred),
        "precision_macro": precision_score(
            y_true, y_pred, average="macro", zero_division=0
        ),
        "recall_macro": recall_score(y_true, y_pred, average="macro", zero_division=0),
        "f1_macro": f1_score(y_true, y_pred, average="macro", zero_division=0),
        "f1_par_classe": {
            str(label): score
            for label, score in zip(
                labels,
                f1_score(y_true, y_pred, labels=labels, average=None, zero_division=0),
            )
        },
        "recall_par_classe": {
            str(label): score
            for label, score in zip(
                labels,
                recall_score(
                    y_true, y_pred, labels=labels, average=None, zero_division=0
                ),
            )
        },
    }


def save_confusion_matrix(
    y_true: pd.Series,
    y_pred: np.ndarray,
    class_names: list[str],
    output_path: Path,
) -> None:
    """Exporte une matrice de confusion lisible."""

    labels = list(range(len(class_names)))
    fig, ax = plt.subplots(figsize=(7, 6))
    ConfusionMatrixDisplay.from_predictions(
        y_true,
        y_pred,
        labels=labels,
        display_labels=class_names,
        cmap="Blues",
        colorbar=False,
        ax=ax,
    )
    ax.set_title("Matrice de confusion — jeu de test")
    fig.tight_layout()
    fig.savefig(output_path, dpi=160)
    plt.close(fig)


def save_permutation_importance(
    fitted_model: BaseEstimator,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    output_path: Path,
) -> list[dict[str, float | str]]:
    """Mesure la baisse de F1 macro après permutation de chaque variable brute.

    Cette importance est prédictive et ne démontre aucune relation causale.
    """

    result = permutation_importance(
        fitted_model,
        X_test,
        y_test,
        scoring="f1_macro",
        n_repeats=5,
        random_state=RANDOM_STATE,
        n_jobs=-1,
    )
    importance = pd.DataFrame(
        {
            "variable": X_test.columns,
            "importance_moyenne": result.importances_mean,
            "ecart_type": result.importances_std,
        }
    ).sort_values("importance_moyenne", ascending=False)

    plot_data = importance.sort_values("importance_moyenne").tail(15)
    fig, ax = plt.subplots(figsize=(9, 5.5))
    ax.barh(
        plot_data["variable"],
        plot_data["importance_moyenne"],
        xerr=plot_data["ecart_type"],
        color="#3B82F6",
        alpha=0.85,
    )
    ax.axvline(0, color="black", linewidth=0.8)
    ax.set_xlabel("Baisse moyenne du F1 macro après permutation")
    ax.set_title("Importance prédictive des variables (non causale)")
    fig.tight_layout()
    fig.savefig(output_path, dpi=160)
    plt.close(fig)
    return _json_value(importance.to_dict(orient="records"))


def _predict_probabilities(model: BaseEstimator, X: pd.DataFrame) -> np.ndarray | None:
    """Retourne les probabilités si le modèle les fournit."""

    if hasattr(model, "predict_proba"):
        return model.predict_proba(X)
    return None


def run_experiment(config: ExperimentConfig) -> dict[str, Any]:
    """Exécute une expérience complète et sauvegarde tous ses artefacts."""

    print(f"\n{'=' * 78}\n{config.title}\n{'=' * 78}")
    data = load_harmonized_data()
    X, y, metadata = prepare_experiment_data(data, config)
    print(f"Observations disponibles : {len(y):,}".replace(",", " "))
    print("Distribution des classes :", y.value_counts().sort_index().to_dict())
    print("Valeurs manquantes dans les prédicteurs :", int(X.isna().sum().sum()))

    indices = np.arange(len(y))
    train_indices, test_indices = train_test_split(
        indices,
        test_size=0.20,
        random_state=RANDOM_STATE,
        stratify=y,
    )
    X_train, X_test = X.iloc[train_indices], X.iloc[test_indices]
    y_train, y_test = y.iloc[train_indices], y.iloc[test_indices]
    metadata_test = metadata.iloc[test_indices].reset_index(drop=True)

    minimum_class_size = int(y_train.value_counts().min())
    n_splits = min(5, minimum_class_size)
    if n_splits < 2:
        raise ValueError("Effectif insuffisant pour une validation croisée stratifiée.")
    cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=RANDOM_STATE)

    search = GridSearchCV(
        build_pipeline(config),
        param_grid=config.param_grid,
        scoring="f1_macro",
        cv=cv,
        # Séquentiel pour éviter les conflits natifs XGBoost/joblib observés
        # sous Windows + Python 3.13. L'algorithme reste strictement identique.
        n_jobs=1,
        refit=True,
        return_train_score=False,
        verbose=1,
        error_score="raise",
    )
    fit_parameters: dict[str, Any] = {}
    automatic_class_weights: dict[str, float] | None = None
    if config.balance_sample_weights:
        # Les poids sont déduits uniquement de la distribution de y_train.
        sample_weights = compute_sample_weight(class_weight="balanced", y=y_train)
        fit_parameters["modele__sample_weight"] = sample_weights
        automatic_class_weights = {
            str(class_value): float(sample_weights[y_train.to_numpy() == class_value][0])
            for class_value in sorted(y_train.unique())
        }
    search.fit(X_train, y_train, **fit_parameters)
    fitted_model: BaseEstimator = search.best_estimator_

    # LinearSVC ne produit pas de probabilités. La calibration est ajustée avec
    # des plis internes exclusivement sur l'ensemble d'entraînement.
    if config.calibrate_linear_svm:
        fitted_model = CalibratedClassifierCV(
            estimator=search.best_estimator_, method="sigmoid", cv=3, n_jobs=-1
        )
        fitted_model.fit(X_train, y_train)

    dummy = DummyClassifier(strategy="most_frequent", random_state=RANDOM_STATE)
    dummy.fit(X_train, y_train)

    y_pred = fitted_model.predict(X_test)
    dummy_pred = dummy.predict(X_test)
    test_metrics = compute_metrics(y_test, y_pred)
    baseline_metrics = compute_metrics(y_test, dummy_pred)
    report = classification_report(
        y_test,
        y_pred,
        labels=list(range(len(config.class_names))),
        target_names=config.class_names,
        zero_division=0,
        output_dict=True,
    )

    output_dir = RESULTS_ROOT / config.slug
    output_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(fitted_model, output_dir / "model.joblib")
    save_confusion_matrix(
        y_test, y_pred, config.class_names, output_dir / "confusion_matrix.png"
    )
    feature_importance = save_permutation_importance(
        fitted_model, X_test, y_test, output_dir / "feature_importance.png"
    )

    probabilities = _predict_probabilities(fitted_model, X_test)
    predictions = metadata_test.copy()
    predictions["classe_reelle"] = y_test.to_numpy()
    predictions["classe_predite"] = y_pred
    if probabilities is not None:
        for class_index, class_name in enumerate(config.class_names):
            safe_name = (
                class_name.lower().replace("é", "e").replace("-", "_").replace(" ", "_")
            )
            predictions[f"probabilite_{safe_name}"] = probabilities[:, class_index]
    predictions.to_csv(output_dir / "predictions_test.csv", index=False, encoding="utf-8")

    cv_row = search.cv_results_["mean_test_score"][search.best_index_]
    cv_std = search.cv_results_["std_test_score"][search.best_index_]
    metrics = {
        "modele": config.title,
        "cible": config.target,
        "algorithme": config.algorithm,
        "n_total": len(y),
        "n_train": len(y_train),
        "n_test": len(y_test),
        "distribution_classes": y.value_counts().sort_index().to_dict(),
        "ameliorations_qualite_donnees": {
            "indicateurs_valeurs_manquantes": config.add_missing_indicators,
            "regroupement_categories_rares": (
                "seuil calculé par sqrt(n_train)"
                if config.group_rare_categories
                else False
            ),
            "standardisation_robuste": (
                config.scale_numeric and config.robust_numeric_scaling
            ),
            "poids_classes_automatiques": automatic_class_weights,
        },
        "validation_croisee": {
            "nombre_plis": n_splits,
            "f1_macro_moyen": cv_row,
            "f1_macro_ecart_type": cv_std,
        },
        "meilleurs_parametres": search.best_params_,
        "test": test_metrics,
        "baseline_test": baseline_metrics,
        "classification_report": report,
        "importance_variables": feature_importance,
        "note_importance": "Importance prédictive par permutation, sans interprétation causale.",
    }
    with (output_dir / "metrics.json").open("w", encoding="utf-8") as handle:
        json.dump(_json_value(metrics), handle, ensure_ascii=False, indent=2)

    print("Meilleurs paramètres :", search.best_params_)
    print(f"F1 macro CV : {cv_row:.4f} ± {cv_std:.4f}")
    print(f"F1 macro test : {test_metrics['f1_macro']:.4f}")
    print(f"F1 macro baseline : {baseline_metrics['f1_macro']:.4f}")
    print("\nRapport de classification :")
    print(
        classification_report(
            y_test,
            y_pred,
            labels=list(range(len(config.class_names))),
            target_names=config.class_names,
            zero_division=0,
        )
    )
    print("Exemples de prédictions :")
    print(predictions.head(5).to_string(index=False))
    return _json_value(metrics)


def comparison_row(metrics: dict[str, Any]) -> dict[str, Any]:
    """Aplatit les métriques principales pour le tableau comparatif."""

    return {
        "modele": metrics["modele"],
        "cible": metrics["cible"],
        "algorithme": metrics["algorithme"],
        "n_total": metrics["n_total"],
        "n_train": metrics["n_train"],
        "n_test": metrics["n_test"],
        "f1_macro_cv": metrics["validation_croisee"]["f1_macro_moyen"],
        "f1_macro_cv_ecart_type": metrics["validation_croisee"][
            "f1_macro_ecart_type"
        ],
        "accuracy_test": metrics["test"]["accuracy"],
        "precision_macro_test": metrics["test"]["precision_macro"],
        "recall_macro_test": metrics["test"]["recall_macro"],
        "f1_macro_test": metrics["test"]["f1_macro"],
        "f1_macro_baseline": metrics["baseline_test"]["f1_macro"],
    }


def save_comparison(metrics_list: list[dict[str, Any]]) -> Path:
    """Sauvegarde la comparaison descriptive des quatre cibles distinctes."""

    RESULTS_ROOT.mkdir(parents=True, exist_ok=True)
    output_path = RESULTS_ROOT / "comparaison_modeles.csv"
    pd.DataFrame([comparison_row(item) for item in metrics_list]).to_csv(
        output_path, index=False, encoding="utf-8"
    )
    return output_path
