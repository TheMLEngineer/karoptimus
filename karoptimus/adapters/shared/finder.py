"""llama.cpp turns a text into a place, a list of numbers. Two texts that mean the same get places close together."""

from pathlib import Path

from karoptimus.adapters.shared.engine import NoEngine


class TextPlaces:
    """It's small, so a card nearly always has room for it. Without a card the processor does it."""

    def __init__(self, model: Path, context: int, on_card: bool = True):
        try:
            import llama_cpp
        except ImportError as error:
            raise NoEngine("llama-cpp-python isn't installed") from error
        self._llama = llama_cpp.Llama(str(model), n_gpu_layers=-1 if on_card else 0, n_ctx=context,
                                      n_batch=context, n_ubatch=context, embedding=True, verbose=False,
                                      offload_kqv=on_card, op_offload=on_card)

    def place(self, text: str) -> list[float]:
        """Of length 1, so that the product of two of them says how close they are."""
        found = self._llama.embed(text, normalize=True, truncate=True)
        return [round(float(value), 5) for value in found]

    def close(self) -> None:
        self._llama.close()
