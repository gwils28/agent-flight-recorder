"""Labels of every reader-facing string in figures and course outputs, in both languages."""

from __future__ import annotations

LANGS = ("fr", "en")
_current = "en"

LABELS: dict[str, dict[str, str]] = {
    "lang": {"fr": "fr", "en": "en"},
    "msg.answer": {"fr": "Réponse :", "en": "Answer:"},
    "msg.no_copy": {"fr": "sans copie :", "en": "without copy:"},
    "msg.copy": {"fr": "avec copie :", "en": "with copy:   "},
    "msg.cost_ratio": {"fr": "coût naïf / coût correct =", "en": "naive cost / correct cost ="},
    "msg.stopped": {"fr": "{error} après {s} s", "en": "{error} after {s} s"},
    "msg.bench": {
        "fr": "{n} trajectoires concurrentes, {spans} spans, {wrong} au mauvais tenant",
        "en": "{n} concurrent trajectories, {spans} spans, {wrong} with a wrong tenant",
    },
    "msg.overhead": {
        "fr": "surcoût par span, P95 : {ms} ms (cible : moins de 1 ms)",
        "en": "overhead per span, P95: {ms} ms (target: under 1 ms)",
    },
    "msg.two_traces": {"fr": "deux traces distinctes :", "en": "two distinct traces:"},
    "msg.linked": {"fr": "liées entre elles :", "en": "linked together:"},
    "msg.stored": {"fr": "Part du volume stockée :", "en": "Share of the volume stored:"},
    "msg.erased": {"fr": "spans effacés :", "en": "spans erased:"},
    "msg.after_erase": {"fr": "après effacement :", "en": "after erasure:"},
    "msg.audit": {"fr": "journal :", "en": "audit log:"},
    "msg.faithful": {"fr": "Rejeu fidèle :", "en": "Faithful replay:"},
    "msg.fisher": {
        "fr": "témoin {control}/5, contrefactuel 0/5 : p = {p}",
        "en": "control {control}/5, counterfactual 0/5: p = {p}",
    },
    "glossary.term": {"fr": "Français", "en": "English"},
    "glossary.other": {"fr": "Anglais", "en": "French"},
    "glossary.definition": {"fr": "Définition", "en": "Definition"},
    "waterfall.title": {
        "fr": "Une trajectoire = une trace",
        "en": "One trajectory = one trace",
    },
    "waterfall.x": {"fr": "Temps depuis le début (ms)", "en": "Time since start (ms)"},
    "waterfall.ok": {"fr": "réussi", "en": "ok"},
    "waterfall.error": {"fr": "en erreur", "en": "error"},
    "bias.rate": {"fr": "Taux d'échec (%)", "en": "Failure rate (%)"},
    "bias.p95": {"fr": "Latence P95 (s)", "en": "P95 latency (s)"},
    "bias.true": {"fr": "Réalité", "en": "Truth"},
    "bias.naive": {"fr": "Stockage, naïf", "en": "Store, naive"},
    "bias.weighted": {"fr": "Stockage, repondéré", "en": "Store, weighted"},
    "bias.title": {
        "fr": "Sans poids, le stockage exagère les échecs et la latence (données simulées)",
        "en": "Without weights, the store inflates failures and latency (simulated data)",
    },
    "replays.title": {
        "fr": "Plus un bug est rare, plus « ça passe chez moi » ne prouve rien",
        "en": "The rarer the bug, the less 'works on my machine' proves",
    },
    "replays.x": {"fr": "Probabilité du bug par exécution", "en": "Bug probability per run"},
    "replays.y": {
        "fr": "Exécutions pour le voir (confiance 95 %)",
        "en": "Runs needed to see it (95% confidence)",
    },
    "replays.point": {"fr": "3 % : {n} exécutions", "en": "3%: {n} runs"},
    "ceiling.title": {
        "fr": "La fenêtre plafonne la précision, quel que soit le modèle (Who&When)",
        "en": "The window caps accuracy, whatever the model (Who&When)",
    },
    "ceiling.x": {
        "fr": "Demi-fenêtre autour du premier suspect (étapes)",
        "en": "Half-window around the first suspect (steps)",
    },
    "ceiling.y": {"fr": "Précision d'étape maximale (%)", "en": "Maximum step accuracy (%)"},
    "table.metric": {"fr": "Mesure", "en": "Metric"},
    "table.value": {"fr": "Valeur", "en": "Value"},
    "table.suspect": {"fr": "Suspect", "en": "Suspect"},
    "table.control": {"fr": "Échecs, bras témoin", "en": "Failures, control arm"},
    "table.counterfactual": {"fr": "Échecs, contrefactuel", "en": "Failures, counterfactual"},
    "table.verdict": {"fr": "Verdict", "en": "Verdict"},
    "verdict.confirmed": {"fr": "confirmé", "en": "confirmed"},
    "verdict.not_confirmed": {"fr": "non confirmé", "en": "not confirmed"},
    "verdict.not_reproducible": {"fr": "non reproductible", "en": "not reproducible"},
    "rules.n": {"fr": "Trajectoires", "en": "Trajectories"},
    "rules.mean_steps": {"fr": "Étapes en moyenne", "en": "Mean number of steps"},
    "rules.coverage": {"fr": "Au moins un suspect trouvé", "en": "At least one suspect found"},
    "rules.symptom_is_cause": {
        "fr": "Premier suspect = étape fautive",
        "en": "First suspect = faulty step",
    },
    "rules.cause_in_window_3": {
        "fr": "Cause à ±3 étapes du suspect",
        "en": "Cause within 3 steps of the suspect",
    },
    "rules.symptom_before_cause": {
        "fr": "Suspect AVANT la cause (fausse alerte)",
        "en": "Suspect BEFORE the cause (false alarm)",
    },
    "e2e.trajectories": {"fr": "Trajectoires envoyées", "en": "Trajectories sent"},
    "e2e.stored_fraction": {"fr": "Part des traces conservée", "en": "Share of traces kept"},
    "e2e.failed_kept": {"fr": "Traces en erreur conservées", "en": "Failed traces kept"},
    "e2e.truncated_traces": {"fr": "Traces tronquées", "en": "Truncated traces"},
    "e2e.wrong_tenant_spans": {"fr": "Spans au mauvais tenant", "en": "Spans with a wrong tenant"},
    "e2e.content_keys_in_tempo": {
        "fr": "Attributs de contenu dans Tempo",
        "en": "Content attributes in Tempo",
    },
    "e2e.leaky_client_pii": {
        "fr": "PII d'un client mal instrumenté, tous stockages",
        "en": "PII from a badly instrumented client, all stores",
    },
    "e2e.true_failure_rate": {"fr": "Taux d'échec réel", "en": "True failure rate"},
    "e2e.naive_failure_rate": {
        "fr": "Taux d'échec naïf, sur Tempo",
        "en": "Naive failure rate, from Tempo",
    },
    "e2e.weighted_failure_rate": {
        "fr": "Taux d'échec repondéré, sur Tempo",
        "en": "Weighted failure rate, from Tempo",
    },
    "e2e.max_cost_gap_per_tenant": {
        "fr": "Écart de coût maximal par tenant",
        "en": "Largest cost gap per tenant",
    },
}


def set_lang(lang: str) -> None:
    global _current
    if lang not in LANGS:
        raise ValueError(f"unknown language: {lang}")
    _current = lang


def t(key: str, **values: object) -> str:
    return LABELS[key][_current].format(**values)


def number(value: float, digits: int = 1) -> str:
    text = f"{value:.{digits}f}"
    return text.replace(".", ",") if _current == "fr" else text


def percent(value: float, digits: int = 1) -> str:
    return number(100 * value, digits) + (" %" if _current == "fr" else "%")
