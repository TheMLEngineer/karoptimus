"""Writes small, valid GGUF files for the tests. No weights of any real model."""

import struct


def text(word: str) -> bytes:
    data = word.encode()
    return struct.pack("<Q", len(data)) + data


def value(found: object) -> bytes:
    if isinstance(found, str):
        return struct.pack("<I", 8) + text(found)
    if isinstance(found, list):
        inner = b"".join(text(word) for word in found) if found and isinstance(found[0], str) else struct.pack(
            f"<{len(found)}I", *found)
        return struct.pack("<IIQ", 9, 8 if found and isinstance(found[0], str) else 4, len(found)) + inner
    return struct.pack("<II", 4, found)


FACTS = {"general.architecture": "llama", "llama.block_count": 2, "llama.context_length": 4096,
         "llama.embedding_length": 64, "llama.attention.head_count": 4, "llama.attention.head_count_kv": 2}
TENSORS = {"token_embd.weight": 3200, "blk.0.attn_q.weight": 6400, "blk.1.attn_q.weight": 6400, "output.weight": 3200}


def gguf(facts: dict = FACTS, tensors: dict = TENSORS, version: int = 3, claimed_facts: int | None = None) -> bytes:
    head = b"GGUF" + struct.pack("<IQQ", version, len(tensors),
                                 len(facts) if claimed_facts is None else claimed_facts)
    head += b"".join(text(name) + value(found) for name, found in facts.items())
    place = 0
    for name, size in tensors.items():
        head += text(name) + struct.pack("<IQIQ", 1, size // 4, 0, place)
        place += size
    return head + b"\0" * (-len(head) % 32) + b"\1" * place
