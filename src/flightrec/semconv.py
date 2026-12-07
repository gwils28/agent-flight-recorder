"""Attribute names, isolated here because every ``gen_ai.*`` name is still in Development status.

Target: semantic-conventions-genai v0.1.0 (2026-11-21).
"""

OPERATION = "gen_ai.operation.name"
PROVIDER = "gen_ai.provider.name"
MODEL = "gen_ai.request.model"
AGENT_NAME = "gen_ai.agent.name"
TOOL_NAME = "gen_ai.tool.name"
CONVERSATION_ID = "gen_ai.conversation.id"
INPUT_TOKENS = "gen_ai.usage.input_tokens"
OUTPUT_TOKENS = "gen_ai.usage.output_tokens"
ERROR_TYPE = "error.type"

# Content attributes: opt-in, masked, and only ever stored in the content vault.
# Written as JSON strings: v0.1.0 asks for structured values, but the Collector redaction
# regexes and the vault both rely on plain strings (see IMPLEMENTATION_NOTES.md).
INPUT_MESSAGES = "gen_ai.input.messages"
OUTPUT_MESSAGES = "gen_ai.output.messages"
SYSTEM_INSTRUCTIONS = "gen_ai.system_instructions"
TOOL_ARGUMENTS = "gen_ai.tool.call.arguments"
TOOL_RESULT = "gen_ai.tool.call.result"
CONTENT_KEYS = (
    INPUT_MESSAGES,
    OUTPUT_MESSAGES,
    SYSTEM_INSTRUCTIONS,
    TOOL_ARGUMENTS,
    TOOL_RESULT,
)

# Operations whose token counts are billed. invoke_agent carries an aggregate: never add it.
INFERENCE_OPERATIONS = frozenset({"chat", "text_completion", "generate_content"})

# Internal conventions.
TENANT = "tenant.id"
RUN_ID = "run.id"
RISK_TIER = "agent.risk_tier"
FORCE_KEEP = "debug.force_keep"
DETECTORS = "flightrec.detectors"
RETRY_ATTEMPT = "retry.attempt"
SAMPLING_WEIGHT = "sampling.weight"  # written by the Collector, after the tail decision

CAPTURE_ENV = "OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT"
