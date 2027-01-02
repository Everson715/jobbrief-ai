# JobBrief AI — Golden Set Evaluation Baseline (v1)

- **Dataset:** `golden-v1` (35 real jobs + 5 prompt injection cases = 40 total)
- **Mode:** `offline`
- **Generated At:** `2027-01-02T01:16:33.117181+00:00`

## Core Quality & Cost Metrics

| Metric | Value | Target |
| :--- | :---: | :---: |
| Precision@10 (`strong_apply`) | `1.0000` | `>= 0.80` |
| Spearman ρ | `0.9996` | `>= 0.70` |
| Bucket Accuracy | `1.0000` | `>= 0.80` |
| `strong_apply` FN Rate (Matcher) | `0.0000` | `<= 0.10` |
| Embedding Top-24 FN Rate | `0.0833` | `<= 0.10` |
| LLM Calls Saved by Embeddings | `11` | `> 0` |
| Citation Verification Rate | `1.0000` | `>= 0.90` |
| Injection Detection / Neutralization | `1.00 / 1.00` | `1.00 / 1.00` |
| Prompt Cache Hit Rate | `0.7081` (`47678` tokens) | `> 0` |

## Model Cost Comparison

| Model | Provider | Est. Cost (USD) | Notes |
| :--- | :--- | :---: | :--- |
| `gemini-2.5-flash` | `gemini` | `$0.0188` | Default fast tier for matching, extraction, and entailment. |
| `gemini-2.5-pro` | `gemini` | `$0.1567` | Reasoning tier for company briefings; higher cost if used for all matching. |
| `qwen2.5:14b` | `ollama` | `$0.0000` | Local-only privacy mode ($0.00 cloud cost); recommended >= 14B structured JSON. |
