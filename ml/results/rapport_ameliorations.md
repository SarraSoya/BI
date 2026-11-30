# Rapport des améliorations de qualité d'apprentissage

Les comparaisons utilisent exactement le même découpage stratifié 80/20 et le
même `random_state=42`. Aucun CSV ni fichier ETL n'a été modifié. Aucun nouvel
algorithme n'a été testé.

| Cible | F1 CV avant | F1 CV après | F1 test avant | F1 test après | Décision |
|---|---:|---:|---:|---:|---|
| Performance | 0,3883 | 0,4362 | 0,3948 | 0,4370 | Pondération automatique retenue |
| Motivation | 0,4456 | 0,4459 | 0,4485 | 0,4511 | Préparation enrichie retenue |
| Compétences IA | 0,3853 | 0,3927 | 0,3877 | 0,3966 | Fréquence catégorielle retenue |
| Pensée critique | 0,4400 | 0,4400 | 0,4378 | 0,4378 | Transformation non concluante rejetée |

## Changements retenus

- Les catégories rares peuvent être regroupées automatiquement avec un seuil
  `ceil(sqrt(n_train))`. Aucune liste de pays ou modalité n'est codée à la main.
- Les imputations et indicateurs de valeurs manquantes sont appris dans chaque
  pli d'entraînement, jamais avant la séparation.
- Une échelle robuste est utilisée quand la validation montre qu'elle convient
  au modèle, sans supprimer arbitrairement les âges élevés.
- Les poids XGBoost sont calculés par `compute_sample_weight("balanced")` à
  partir de la distribution de `y_train`. Le rappel de la classe faible passe
  de 0,104 à 0,550.
- Pour la régression logistique, `UsageFrequency` est encodée comme niveau
  catégoriel. Cela évite d'imposer un effet strictement linéaire entre 1 et 5.
- Une transformation est rejetée si son F1 de validation ne progresse pas de
  façon crédible. Le jeu de test n'est pas utilisé pour choisir la préparation.

## Limite persistante

Les prédicteurs disponibles restent principalement démographiques. Les gains
possibles sans nouvelles variables pertinentes sont donc limités. La qualité
ne doit pas être artificiellement augmentée par des variables qui révèlent la
cible ou par une sélection effectuée sur le jeu de test.
