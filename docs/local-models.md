# Running a model on your own computer

The AI suggestions (reading formulas as LaTeX, suggesting a figure's alt text) can use a vision
model that runs on your own computer or on a server your organisation controls. Nothing then
leaves your network. The tool talks to any server with the OpenAI API ("OpenAI-compatible
endpoint" in Settings).

Every suggestion is checked by a person before it is used. A model you run yourself is usually
smaller than a cloud model, so check its answers with extra care, above all numbers read from
charts.

## Pick a server

| Server | Licence | Good for | Usual address |
|---|---|---|---|
| [Ollama](https://ollama.com) | MIT | Windows, macOS and Linux laptops, with or without a graphics card | `http://localhost:11434/v1` |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) (`llama-server`) | MIT | Any system; the most control over memory and speed | `http://localhost:8080/v1`, or the port it prints |
| [LM Studio](https://lmstudio.ai) | Proprietary; free for personal and internal business use | A desktop app with a model browser | `http://localhost:1234/v1` |
| [vLLM](https://docs.vllm.ai) | Apache-2.0 | A Linux server with an NVIDIA graphics card (on Windows, only through WSL) | `http://<server>:8000/v1` |

In Settings, choose **OpenAI-compatible endpoint**, press the button for your server (or type its
address), then **Test connection and list models**. Where the server says so, the list shows
which models read images. The settings page also shows the licence of a model's weights and any
restriction the tool knows about.

## Pick a model

Choose a model that reads images ("vision"). Check the licence of its **weights** as well as
the server's: some open models restrict commercial use, or use by organisations in the EU.

| Model | Weights | Notes |
|---|---|---|
| Qwen3.5 (4B, 9B) | Apache-2.0 | Strong on charts for its size. The tool turns its step-by-step "thinking" off. |
| Qwen3-VL (2B to 32B) | Apache-2.0 | Good all-rounder. |
| Gemma 4 (E2B, E4B, 12B, 31B) | Apache-2.0 | Easy to install with Ollama. |
| PaddleOCR-VL | Apache-2.0 | A small specialist for formulas. It can't describe figures. |
| Granite Vision | Apache-2.0 | Small; trained on charts and documents. |
| Qwen2.5-VL 3B | Qwen Research License | **Non-commercial use only.** |
| Gemma 3 | Gemma Terms of Use | Use restrictions apply; Gemma 4 is Apache-2.0. |
| Llama 3.2 Vision, Llama 4 | Llama Community License | **The image rights are not granted to people or companies based in the EU.** |
| dots.ocr | MIT plus a licence agreement | **Its agreement forbids document scanning and digitising publications.** |

Licences were checked against each model's licence file in December 2026. They can change, so
read the licence of the exact model you download.

With Ollama, for example:

```bash
ollama pull gemma4:e4b      # or qwen3-vl:8b
```

Then choose the model in Settings and turn the endpoint on.

## Hardware and speed

- **A laptop without a graphics card** (16 GB of memory): use a model of 2B to 4B
  parameters. Expect tens of seconds per image, so a book with thousands of formulas takes
  hours. The formula model built into the tool is usually the better choice there.
- **A Mac with Apple Silicon**: a 4B to 9B model answers in a few seconds per image.
- **A computer with an NVIDIA graphics card** (12 GB or more): a 9B model answers in a few
  seconds; a server like vLLM can answer several at once.

**Requests at a time** in Settings is how many images a formula pass sends at once. Keep it at 1
for a model on a laptop or Mac: sending more only makes each answer slower. Raise it to 2 to 4
for a graphics card whose server is set to run that many at once (Ollama's
`OLLAMA_NUM_PARALLEL`, llama.cpp's `--parallel`), or higher for vLLM.

## Security

Ollama, llama.cpp and LM Studio accept requests without a key by default. That is fine while they
listen only on this computer (`localhost`). If you run one on a server for others to use, turn on
its API key, put it behind HTTPS, and save the key in Settings: the tool keeps it in your
operating system's keychain.
