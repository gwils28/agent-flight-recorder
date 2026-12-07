# Glossary / Glossaire

| English | Français | Definition | Définition |
|---|---|---|---|
| trajectory | trajectoire | Everything an agent does to answer one request. | Tout ce que fait un agent pour répondre à une demande. |
| span | span | One timed operation, with a status and attributes. | Une opération chronométrée, avec un statut et des attributs. |
| trace | trace | A tree of spans sharing one `trace_id`. | Un arbre de spans partageant un même `trace_id`. |
| orphan span | span orphelin | A span that lost its parent and starts a trace of its own. | Un span qui a perdu son parent et forme sa propre trace. |
| segment | segment | A part of a trajectory without any human wait. | Une partie de trajectoire sans attente humaine. |
| tenant | tenant | A customer sharing the platform with others. | Un client qui partage la plateforme avec d'autres. |
| baggage | baggage | Key-value pairs that travel with the trace context. | Des paires clé-valeur qui voyagent avec le contexte de trace. |
| head sampling | échantillonnage au départ | Deciding to keep a trace before it runs. | Décider de garder une trace avant son exécution. |
| tail sampling | échantillonnage après coup | Deciding to keep a trace once it is complete. | Décider de garder une trace une fois complète. |
| sampling weight | poids d'échantillonnage | Number of traces that a kept trace stands for (1/π). | Nombre de traces que représente une trace conservée (1/π). |
| content vault | vault de contenu | Encrypted short-retention store for prompts and answers. | Stockage chiffré à rétention courte des prompts et réponses. |
| silent failure | échec silencieux | A wrong answer with an OK status. | Une mauvaise réponse avec un statut OK. |
| symptom | symptôme | The first step where something looks wrong. | La première étape où quelque chose semble anormal. |
| cause | cause | The step whose correction removes the failure. | L'étape dont la correction supprime l'échec. |
| faithful replay | rejeu fidèle | Rerunning the agent on recorded outputs only. | Relancer l'agent sur les seules sorties enregistrées. |
| counterfactual | contrefactuel | A replay where one recorded result is corrected. | Un rejeu où un résultat enregistré est corrigé. |
| control arm | bras témoin | The same restart with the original result. | La même reprise avec le résultat d'origine. |
| PII | PII (données personnelles) | Data that identifies a person. | Des données qui identifient une personne. |
