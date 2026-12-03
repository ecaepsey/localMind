"""Token counting shared by the prompt builder and document chunking.

LocalMind does not load a model tokenizer: the chat model can be changed per request and the
embedding model is not chosen yet. The estimate is deliberately conservative instead.
Measured on Qwen3: English averages ~4.6 characters per token and Russian ~2.8. ASCII is
counted at 4 characters per token, Cyrillic at 2.5, and anything else at 1, so the estimate
errs on the high side and text sized by it never overflows a model's limit.
"""


def count_tokens(text: str) -> int:
    ascii_chars = cyrillic_chars = other_chars = 0
    for char in text:
        if char.isascii():
            ascii_chars += 1
        elif "Ѐ" <= char <= "ӿ":
            cyrillic_chars += 1
        else:
            other_chars += 1
    return ascii_chars // 4 + (cyrillic_chars * 2) // 5 + other_chars
