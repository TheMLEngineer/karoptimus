# Case studies

Real runs, with what was expected before and what came out. One machine so far: a laptop with an Intel Core i9-14900HX and an NVIDIA GeForce RTX 4090 Laptop GPU with 16 GB, Ubuntu 26.04.

## 1. Is the speed forecast true? Qwen3 14B, December 26, 2026

**The question.** `karoptimus match` says which AI fits and how fast it will write, before anything is downloaded. Until this day only a tiny model with half a billion parameters had really run here. So the forecast for a model 20 times larger was a claim.

**The forecast, made first.** On December 25 a quick check measured 505.8 GB/s inside the graphics memory and calibrated itself with the tiny model. From that and the size of the file, `match` said: Qwen3 14B, about 43 tokens per second, with 2,048 tokens in the chat. The limit that physics sets is 56.9.

**The measurement.** The file has 9.0 GB, and its SHA-256 was checked against the pinned one. `karoptimus setup` passed all four gates: every layer on the card, three equal and right answers at temperature 0, faster than half of the forecast, faster than people read. Thinking was switched off, and flash attention was on. Then the speed was measured at four lengths of the chat, three times each, 128 tokens a time.

| Room for the chat | Tokens in the chat | Limit | Forecast | Measured | Measured / forecast | Equal answers |
| --- | --- | --- | --- | --- | --- | --- |
| 512 | 256 | 58.8 | 44.8 | **54.2** | 1.21 | 3 of 3 |
| 512 | 384 | 58.7 | 44.6 | **53.9** | 1.21 | 3 of 3 |
| 4,096 | 2,048 | 56.9 | 43.0 | **52.2** | 1.21 | 3 of 3 |
| 4,096 | 3,968 | 54.9 | 41.3 | **50.6** | 1.23 | 3 of 3 |

All speeds are in tokens per second. The engine counts 41 layers for this model, the 40 of the file and the output layer, and all 41 were on the card.

**What was right.** The model fits, as forecast. It stays below the physical limit, at 92% of it. And the forecast bends the right way: from the short to the long chat it says 8% slower, and 7% were measured.

**What was wrong.** The forecast was too careful by 21%. The reason is one number. It assumes that 80% of the memory speed reaches the model, a usual value and not one from this machine. Here it's about 93%. The tiny model can't show that: it reads so little that nearly half of its time is a fixed cost for each token.

**What helps.** A second model of a middle size measures that share. With the result of Qwen3 4B from the same day (140.7 tokens per second at 2,048 tokens), the same formula says 49.8 for the large model, 5% below the 52.2 that were measured. This was worked out afterwards, so it's an explanation and not a second forecast. The program still uses the careful value.

**How to repeat it.**

```bash
karoptimus setup --report mine.zip --model qwen3-14b-q4_k_m --context 4096 --download
```

```bash
python tools/measure_model.py mine.zip qwen3-14b-q4_k_m --context 512 4096
```

**What this doesn't show.** It's one card, one model family and one engine (llama.cpp through Vulkan). On a processor without a card, or with a chat that spills out of the graphics memory, the shares are others.

### Follow-up on the evening of the same day: a measured share instead of the usual one

The review board decided that a second model of a middle size may replace the usual 80%. `karoptimus setup` measured Qwen3 4B (2.5 GB): 155.9 tokens per second with a short chat. The next quick check worked out this machine's own share from it, 92.3%, and `match` then said 49 tokens per second for Qwen3 14B instead of 43. After that, Qwen3 14B was measured once more.

| Room for the chat | Tokens in the chat | Forecast in the morning | Forecast now | Measured now | Measured / forecast now |
| --- | --- | --- | --- | --- | --- |
| 512 | 256 | 44.8 | 51.3 | **54.0** | 1.05 |
| 512 | 384 | 44.6 | 51.2 | **53.8** | 1.05 |
| 4,096 | 2,048 | 43.0 | 49.3 | **52.0** | 1.06 |
| 4,096 | 3,968 | 41.3 | 47.4 | **50.3** | 1.06 |

The model writes 5 to 6% faster than forecast now, not 21 to 23%. The forecast is still on the careful side. The new forecast rests only on the 0.5 GB and the 2.5 GB model. The 14B model isn't part of it, but its speed was known from the morning, so this checks the method on one machine and isn't a blind test.
