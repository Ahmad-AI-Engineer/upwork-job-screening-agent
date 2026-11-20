# Upwork Agent Model Costs

Every candidate model priced against our actual remaining workload, so the cheapest viable option can be chosen on numbers rather than impressions.

**These are estimates, not final prices.** Input tokens are measured from the real job data and are reliable. Output tokens are projected, so actual spend will vary — most of all on reasoning models, which bill hidden thinking tokens.

## Workload

Jobs remaining

10,313

API calls

1,032

Input tokens

2.09M

Output tokens

0.41M

One-time column = finishing the 10,313 unclassified jobs. Monthly column = the live agent at roughly 100 jobs/day (about 3,000/month). Every model listed supports JSON schema output, which our code requires.

## Full comparison

| Model | In $/M | Out $/M | One-time | Monthly | Context |
| --- | --- | --- | --- | --- | --- |
| Free |  |  |  |  |  |
| nvidia/nemotron-3.5-super-vl:free | 0.000 | 0.000 | $0.00 | $0.00 | 1000k |
| inclusionai/ling-3.2-flash:free | 0.000 | 0.000 | $0.00 | $0.00 | 1048k |
| baidu/ernie-5.5-flash-preview:free | 0.000 | 0.000 | $0.00 | $0.00 | 1024k |
| Ultra-budget — under $0.25 |  |  |  |  |  |
| meta-llama/llama-3.1-8b-instruct | 0.020 | 0.040 | $0.06 | $0.10 | 131k |
| openai/gpt-oss-20b | 0.018 | 0.090 | $0.07 | $0.10 | 131k |
| mistralai/mistral-nemo | 0.029 | 0.030 | $0.07 | $0.14 | 131k |
| mistralai/mistral-small-24b-instruct-2501 | 0.050 | 0.080 | $0.14 | $0.24 | 32k |
| google/gemma-3-12b-it | 0.050 | 0.150 | $0.17 | $0.26 | 131k |
| google/gemma-3-27b-it | 0.080 | 0.160 | $0.23 | $0.40 | 131k |
| Budget — $0.25 to $0.60 |  |  |  |  |  |
| qwen/qwen3.5-flash-02-23 | 0.065 | 0.260 | $0.24 | $0.35 | 1000k |
| mistralai/mistral-small-3.2-24b-instruct | 0.075 | 0.200 | $0.24 | $0.39 | 256k |
| deepseek/deepseek-v4-flash-0731 | 0.062 | 0.300 | $0.25 | $0.35 | 1048k |
| deepseek/deepseek-v4-flash | 0.090 | 0.180 | $0.26 | $0.45 | 1048k |
| openai/gpt-5-nano | 0.050 | 0.400 | $0.27 | $0.32 | 400k |
| qwen/qwen3-32b | 0.080 | 0.280 | $0.28 | $0.43 | 131k |
| meta-llama/llama-4-scout | 0.100 | 0.300 | $0.33 | $0.52 | 1310k |
| google/gemini-2.5-flash-lite | 0.100 | 0.400 | $0.37 | $0.55 | 1048k |
| mistralai/ministral-8b-2512 | 0.150 | 0.150 | $0.37 | $0.71 | 262k |
| anthropic/claude-haiku-5.5recommended | 0.100 | 0.500 | $0.41 | $0.57 | 1000k |
| openai/gpt-oss-120b | 0.150 | 0.600 | $0.56 | $0.82 | 131k |
| Mid-range — $1 to $2 |  |  |  |  |  |
| openai/gpt-5-mini | 0.250 | 2.000 | $1.34 | $1.60 | 400k |
| google/gemini-2.5-flash | 0.300 | 2.500 | $1.65 | $1.95 | 1048k |
| mistralai/mistral-medium-3.1 | 0.440 | 2.200 | $1.82 | $2.51 | 131k |
| Premium |  |  |  |  |  |
| anthropic/claude-sonnet-5.5 | 2.000 | 10.000 | $8.28 | $11.40 | 1000k |
| openai/gpt-5.5in use now | 5.000 | 30.000 | $22.75 | $29.70 | 1050k |

GPT-5.5, GPT-5 Mini and GPT-5 Nano are reasoning models: they bill hidden thinking tokens on top of the visible answer, so their real cost runs roughly two to three times the figures above. GPT-5.5 lands nearer $55 one-time and $85/month in practice. Every other model in the table bills only what it returns, so those figures hold.

## What the free tier actually costs

Free models are genuinely $0 per token, but three limits decide whether they fit:

- **Daily cap.** 50 requests/day until $10 of credits has been purchased, then 1,000/day. Our 1,032 calls means roughly 21 days on the lower tier against about 2 days on the higher one, so reaching a workable speed requires buying $10 regardless.
- **Rate limit.** 20 requests/minute, which by itself stretches the run across at least 52 minutes of continuous calling.
- **Data policy.** Several free models are only reachable with the model-training setting enabled, meaning client job descriptions could be used for training. Paid models do not log by default.

## Recommendation

### Buy $10 in OpenRouter credits

$10

One purchase covers all three needs:

- One-time classification of the remaining 10,313 jobs — under $1 on a budget model
- Accuracy validation runs — under $1
- Unlocks the 1,000/day free tier, so the live agent runs at **$0/month**

Suggested split: run the one-time bulk classification on **claude-haiku-5.5** (fast, no training exposure, about $0.41) and run the ongoing production agent on a **free model**, since 100 jobs/day sits well inside the 1,000/day cap. That takes the free-tier saving where cost actually recurs, without the two-day delay or the privacy tradeoff on the bulk run.

If the absolute floor matters more than model familiarity, **mistral-nemo** or **llama-3.1-8b** finish the same job for about $0.07.

## Before committing

We already hold 9,130 jobs classified by GPT-5.5. Any candidate can be run against that same set and scored on how often it agrees, so the final choice rests on measured accuracy rather than price alone. That test costs under $1 and takes about ten minutes. It matters because this classification becomes the agent's permanent memory: a cheap model that is wrong ends up more expensive than an accurate one.

Prices pulled live from the OpenRouter model catalogue on 19 November 2026. Costs are calculated against our own measured workload and will vary with actual model output.