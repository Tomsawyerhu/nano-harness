# Bailian Qwen3 Pricing Registry Notes

Source: Alibaba Cloud Model Studio model pricing page
(`https://help.aliyun.com/zh/model-studio/model-pricing`), checked
2026-06-01.

The LiteLLM model registry stores one `input_cost_per_token` and one
`output_cost_per_token` per model. Bailian pricing is often tiered by the
single request's input token count, and some models distinguish non-thinking
output from thinking output. This registry therefore uses this estimate:

- Deployment scope: China mainland.
- Currency: CNY. Costs shown by mini-swe-agent are in the same unit even if the
  UI labels them with `$`.
- Tiered models: first published tier, usually the lowest input-token range.
- Models with both non-thinking and thinking prices: explicit `*-instruct`
  entries use non-thinking output price; explicit `*-thinking` entries use
  thinking output price; unsuffixed Qwen3 open-source entries use the thinking
  output price to avoid underestimating default thinking runs.
- Qwen3-VL entries are included for completeness, but ProgramBench normally
  uses text/tool-call chat models.
- `deepseek-v4-pro` is included for ProgramBench DeepSeek runs through the same
  DashScope OpenAI-compatible endpoint. The registry uses the Bailian published
  regular prices of CNY 12/M input tokens and CNY 24/M output tokens. Context
  cache discounts are not represented.
- Batch discounts and context-cache discounts are not represented.

For exact billing, use the Alibaba Cloud bill. This file is for LiteLLM
trajectory cost tracking and run-to-run estimates.
