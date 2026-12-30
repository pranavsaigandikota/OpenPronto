# Pronto on a low-end PC

[Back to the README](../README.md)

You can start with text chat on the CPU. Add voice, vision, and other modules as you need them.

| If you want… | Start here |
| --- | --- |
| Fast responses on an older PC | Try **Qwen2.5 0.5B**, about a 0.4 GB download, for chat. With 8 GB of system RAM, Pronto suggests **Qwen2.5 1.5B**, about 1 GB. Both often fail at file tasks, so check their work. **Qwen2.5 3B** does better but is slower without a GPU. |
| A slow PC and a faster one at home | Run Ollama on the faster PC and set `PRONTO_OLLAMA_HOST=http://<its address>:11434` on the slow one. Ollama has no password, so do this only on a network you trust. |
| Voice without a dedicated GPU | Install the **Voice** module. Pronto can use **Whisper base.en** for English transcription on the CPU and **Piper** for spoken replies. In voice chat, speaking can interrupt Pronto. Headphones can help if it hears its own playback. |
| A lighter workload | Leave **Think** off for everyday questions and install only the modules you use. The sidebar shows memory use and has **Pause**. Pronto can reduce its workload under resource pressure. |
| Screen help or desktop control | Screen images need a vision-capable model. If you have one installed, Pronto switches to it for that question and then switches back. Desktop cursor work also needs compatible tools and is more demanding than chat. Use **Computer → Senses** to turn off screen awareness if you mainly want chat. |

## Use the processor only

**Settings → Performance → Compute answers on → Processor only** keeps everything Pronto asks a model off the graphics card. Use it when the card is weak, or when a game or video editor needs it. In a terminal, use `openpronto models compute cpu`, and `auto` to go back.

- **Used right now** shows what Ollama reports, not what Pronto asked for.
- Pronto checks free memory first. A model that doesn't fit is refused, and Pronto names an installed one that does.
- `openpronto models tune` then tries different numbers of processor threads and keeps the fastest.
- Making video and music needs a graphics card, so those say so and stop. Windows may still draw Pronto's window with the card.

## Bigger models without a graphics card

Pronto can test the models you have on real file tasks and pick the best one for your PC. If the model engine stops because the graphics card is full, Pronto moves the model to the processor and tries again.

On our fast desktop with the graphics card unused, **gpt-oss 20B** passed 11 of 16 tasks it had not been tuned on, at about 19 seconds each. It needs about 13 GB of free memory, so it will not fit on an 8 GB PC. We have not tested a real low-end PC yet.

[How self-fitting works, and all results](SELF_FITTING.md)
