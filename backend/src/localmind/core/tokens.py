"""Token counting shared by the prompt builder, document chunking and the RAG budget.

LocalMind does not load a model tokenizer: the chat model can be changed per request and the
embedding model is configurable. The estimate is deliberately conservative instead, by
character class. Calibrated on 2026-12-03 against Qwen3's real prompt token counts for
English and Russian prose, Markdown with tables and code, and Python source:

- ASCII letters: 4 characters per token
- Cyrillic letters: 2.5 characters per token
- ASCII whitespace: 8 characters per token (runs of indentation merge into few tokens)
- ASCII digits and punctuation: 1.25 characters per token (paths, tables, code)
- anything else: 1 token per character

On those samples the estimate was 2% to 47% above the real count, never below it, so text
sized by it fits the model's limit. (The earlier "4 characters per ASCII character" rule
undercounted Markdown by up to 15%.)
"""

import math


def count_tokens(text: str) -> int:
    letters = cyrillic = whitespace = symbols = other = 0
    for char in text:
        if char.isascii():
            if char.isalpha():
                letters += 1
            elif char.isspace():
                whitespace += 1
            else:
                symbols += 1
        elif "Ѐ" <= char <= "ӿ":
            cyrillic += 1
        else:
            other += 1
    return math.ceil(letters / 4 + cyrillic / 2.5 + whitespace / 8 + symbols / 1.25) + other
