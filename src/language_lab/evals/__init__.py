"""The model evaluator: `language-lab-eval`, a tool beside the app, never part of it.

It generates golden datasets with a reference model (`datasets`), runs candidate OpenRouter
models on a dataset through the app's own prompts and schemas and has a judge model grade each
answer against the golden one (`runner`, `judge`), and keeps comparable reports as run files,
shown by its own web UI (`web`). Nothing here is logged: inputs, golden answers, candidate
answers and rationales are content (AD-15) and only ever reach the files under `--dir`.
"""
