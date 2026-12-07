# Agent Flight Recorder

*[English version](README.md)*

Un cours pratique, adossé à un système qui fonctionne, sur l'observabilité des agents LLM : tracer
une trajectoire avec OpenTelemetry GenAI, échantillonner sans fausser ses statistiques, trouver
l'étape fautive et prouver la cause par rejeu contrefactuel.

**[Lire le cours en ligne](https://gwils28.github.io/agent-flight-recorder/fr/)**

## Commencer

```bash
make install    # nécessite uv
make docs       # construit le cours bilingue (nécessite Quarto)
make preview    # http://localhost:8010
make lab        # l'exercice : corriger six bugs de télémétrie
```

Avec Docker, `make up` démarre la stack complète et `make e2e` vérifie ce que chaque stockage a
réellement reçu. `make help` liste toutes les commandes.

## Contenu

| Partie | Emplacement |
|---|---|
| Cours, 13 pages, FR et EN | `src/fr/`, `src/en/` |
| Lab à six bugs, tests et corrigé | `lab/` |
| Instrumentation : `@agent`, `@tool`, tentatives, échéances, détecteurs en ligne | `src/flightrec/instrumentation.py` |
| Collector à deux étages : métriques exactes, échantillonnage, poids, séparation du contenu | `collector/` |
| Vault de contenu chiffré : rétention, effacement, journal des accès | `src/flightrec/vault.py` |
| Localisation de la faute : règles, puis LLM sur une fenêtre | `src/flightrec/localize.py` |
| Rejeu contrefactuel avec bras témoin | `src/flightrec/replay.py` |
| Stack Docker : Tempo, Prometheus, Grafana, Langfuse en option | `deploy/` |

## Résultats

| Contrôle | Résultat | Source |
|---|---|---|
| Spans au mauvais tenant, 10 000 trajectoires concurrentes | 0 | `results/bench.json` |
| Surcoût d'instrumentation par span, P95 | 0,02 ms | `results/bench.json` |
| Traces en erreur conservées, traces tronquées, fuites de données personnelles | 100 %, 0, 0 | `results/e2e.json` |
| Étape fautive à 3 étapes au plus de la première erreur visible (Who&When, Hand-Crafted) | 36 % | `results/rules_hand_crafted.json` |

**Pas encore mesuré :** le localisateur avec un vrai modèle (`make eval-live`, payant), le rejeu de
TRAIL sur le vrai jeu à accès restreint, la charge à 3 000 trajectoires/s et le coût total de la
télémétrie. L'agent de démonstration et son LLM sont simulés.

Terminologie : [GLOSSARY.md](GLOSSARY.md). Choix et surprises : [IMPLEMENTATION_NOTES.md](IMPLEMENTATION_NOTES.md).
Licence : [MIT](LICENSE).
