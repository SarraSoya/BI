# Quatre modèles prédictifs — IA générative et performance académique

Ce dossier utilise exclusivement les deux CSV harmonisés produits par l'ETL.
Il ne modifie ni l'ETL ni les données. Chaque script est autonome et construit
un pipeline complet : filtrage, séparation stratifiée 80/20, imputation,
encodage, recherche limitée d'hyperparamètres, validation croisée à cinq plis,
comparaison à une baseline et évaluation finale.

La préparation améliore la qualité d'apprentissage sans coder de valeur propre
au dataset : lorsque la validation croisée le confirme, les modalités rares
sont regroupées avec un seuil dérivé de la taille du train, les absences
deviennent des indicateurs et l'échelle numérique est robuste. XGBoost reçoit
des poids de classes calculés automatiquement sur `y_train`. Une transformation
qui réduit le score de validation n'est pas imposée aux autres modèles.

## Installation et exécution

Depuis la racine du projet :

```powershell
python -m pip install -r requirements-ml.txt
python ml/01_performance_xgboost.py
python ml/02_motivation_random_forest.py
python ml/03_ai_literacy_logistic.py
python ml/04_pensee_critique_svm.py
python ml/run_all.py
python -m pytest ml/tests -q
```

## Les quatre algorithmes, simplement

1. **XGBoost — performance.** Plusieurs petits arbres sont ajoutés l'un après
   l'autre ; chaque nouvel arbre corrige une partie des erreurs précédentes.
   Exemple : une combinaison fréquence élevée + profil académique donné peut
   être associée à une amélioration déclarée élevée, même si la relation n'est
   pas linéaire.
2. **Random Forest — motivation.** Beaucoup d'arbres voient des versions
   légèrement différentes des étudiants et votent ensemble. Ce vote réduit la
   fragilité d'un arbre unique.
3. **Régression logistique — compétences IA.** Elle calcule des probabilités de
   classes à partir de poids associés aux variables. C'est une référence simple
   et lisible ; les variables numériques sont standardisées.
4. **SVM linéaire calibré — pensée critique.** Il cherche les frontières qui
   séparent les classes avec la plus grande marge. Le format one-hot et la taille
   du jeu favorisent `LinearSVC` plutôt qu'un noyau RBF coûteux. Une calibration
   sur l'entraînement transforme ensuite ses scores en probabilités.
## Population, classes et variables

Les quatre modèles utilisent uniquement les répondants ayant `UsedChatGPT = 1`
et une cible valide. Les scores 1–2 deviennent la classe 0 (faible), le score 3
la classe 1 (moyenne), et les scores 4–5 la classe 2 (élevée).

Les codes de domaine, niveau et mode sont traités comme des catégories, pas
comme des quantités. `StudyCountry` représente le pays d'étude. `Age` est une
variable numérique. La fréquence 1–5 est numérique dans les modèles 1 à 4.

## Métriques et interprétation

La métrique principale est le **F1 macro**, qui donne le même poids à chaque
classe. Accuracy, précision macro, rappel macro, F1 par classe et matrice de
confusion sont aussi enregistrés. Le rappel de la classe faible mérite une
attention particulière pour les quatre cibles ordinales.

L'importance par permutation mesure la baisse du F1 lorsque l'on mélange une
variable. Elle indique une utilité **prédictive**, jamais une causalité. Les
enquêtes sont autodéclarées et observationnelles ; un modèle ne démontre donc
pas que ChatGPT provoque une amélioration.

Chaque sous-dossier de `results/` contient le pipeline entraîné, les métriques,
la matrice de confusion, les prédictions de test et l'importance des variables.
Les scores des quatre cibles ne désignent pas un « meilleur modèle global » :
chaque modèle doit être comparé à sa propre baseline.
