# Proposal Provider Feasibility

## Final P0 result

`PROVIDER_SELECTED_WITH_SERVER_STRICT_VALIDATION`

The architecture decision authorizes DeepSeek JSON Object mode and moves strict
Semantic conformance to a mandatory server-owned parser. This revises only the
provider-side conformance guarantee; Story Isolation, no-tool execution,
fail-closed behavior and Planner/Core authority remain unchanged.

## Frozen provider decision

| Field | Decision |
|---|---|
| Provider | DeepSeek OpenAI-compatible Chat Completions API |
| Endpoint | `POST https://api.deepseek.com/chat/completions` |
| Model | `deepseek-v4-flash` through central logical-profile configuration |
| Structured-output mode | `response_format={"type":"json_object"}` |
| Provider-native JSON Schema | NO |
| Server strict Semantic Schema | REQUIRED |
| Tools | OMITTED / DISABLED |
| Anthropic-compatible endpoint | REJECTED FOR PROPOSAL STRUCTURED OUTPUT |
| Automatic provider fallback | NO |

## Trusted strictness boundary

```text
Raw DeepSeek assistant content
→ JSON syntax parsing
→ strict server Semantic Result parser
→ unknown-field rejection
→ required/enum/nested-type validation
→ semantic invariant validation
→ deterministic Domain Adapter
```

Malformed, incomplete, empty, extra-field or invariant-invalid output cannot
reach a Domain Adapter. v0.1 has no automatic repair or paid retry loop.

## P0 evidence

- Repository discovery found no existing concrete production-wired no-tool
  Proposal provider; a draft generic client was not injected by the GUI root.
- A live synthetic request proved the selected endpoint/model/authentication
  route was reachable and that no `tools` declaration was required.
- DeepSeek rejected provider-native `json_schema`, matching its documentation.
- DeepSeek documents `json_object` as its no-tools JSON Output mode.
- The Anthropic-compatible endpoint supports Schema only as tool input and is
  excluded.
- The API secret is not stored in source, tests, receipts or these reports.

## Failure and diagnostics boundary

The concrete client must map timeout, authentication, rate-limit, unavailable,
empty-response and malformed-envelope failures to safe technical errors. Raw
provider errors, complete prompts, source text and secrets must not be returned
to the GUI or placed in default diagnostics.

## Authorization

P0 authorizes P1-P5 under their focused gates. P6 remains frozen until explicit
authorization for a real provider smoke.
