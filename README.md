# Local AI Terminal Assistant

A local AI assistant that runs on your own computer. No accounts, no subscriptions, no cloud.
Models are downloaded once and then work offline.

## What it does

- Chat with local GGUF models (Qwen, Llama, Phi)
- Search the web when a question needs fresh information
- Remember the conversation within a session
- Write and save Python projects on request
- Load custom instructions ("skills") from a text file
- Use your NVIDIA GPU automatically, or fall back to CPU

## Requirements

Windows, Linux or macOS with Python 3.9 or newer.
An NVIDIA GPU is optional, but answers are much faster with one.

## Install

```bash
git clone https://github.com/YOUR_USERNAME/local-ai-assistant.git
cd local-ai-assistant
python assistant.py
```

That is the whole installation. On the first launch the program installs the libraries it
needs by itself. There is no requirements file to run and nothing to configure.

## First launch

The program scans your model folder and lists what it finds.

- If models are already there, pick one by number and start talking.
- If the folder is empty, search for a model and download it:

```
/hf qwen coder
/model 1
```

Downloads resume automatically and multi-part models are handled for you.

## Commands

Type these directly into the chat.

| Command | What it does |
| :--- | :--- |
| `/help` | Show all commands |
| `/hf <query>` | Find models on Hugging Face |
| `/model <number or name>` | Switch model |
| `/search <query>` | Search the web and answer from the results |
| `/create <task>` | Write a Python project and save it to disk |
| `/projects` | List saved projects |
| `/run <number>` | Run a saved project (asks for confirmation first) |
| `/skill add <url>` | Save an instruction file from GitHub or Hugging Face |
| `/skill use <name>` | Turn a skill on |
| `/memory show` | Show what the assistant remembers so far |
| `/tokens <n>` | Limit answer length |
| `/temp <n>` | Set creativity, 0.0 to 2.0 |
| `/clear` | Start a fresh conversation |
| `/cache` | List downloaded models and their sizes |
| `/nuke` | Delete downloaded models to free disk space |
| `/exit` | Quit |

Anything that does not start with `/` is sent to the model as a normal message.

## Where your files are

| Folder | Contents |
| :--- | :--- |
| `D:\hf\gguf` | Downloaded models |
| `D:\ai_projects` | Projects created with `/create` |
| `D:\ai_skills` | Saved skill files |

To store models somewhere else, change `CACHE_DIR` at the top of `assistant.py`.
On Linux or macOS you should change it to a normal path such as `~/ai/models`.

## Optional: Hugging Face token

Only needed for gated models or higher download limits.
Create a read token at huggingface.co/settings/tokens and save it as a single line in
`D:\hf\hf_token.txt`. The program picks it up on startup.

## Optional: GPU acceleration

If answers are slow and you have an NVIDIA card, the CPU build of the inference library
was probably installed. Replace it with the CUDA build:

```bash
pip uninstall llama-cpp-python -y
pip install llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cu126
```

If a model does not fit in video memory, offload fewer layers with `/layers 20`,
or use `/layers 0` to run entirely on CPU.

## License

MIT. See [LICENSE](LICENSE).

## Note

Generated code is written by a language model and is not reviewed. Read it before running it.
Model answers can be wrong; verify anything important.
