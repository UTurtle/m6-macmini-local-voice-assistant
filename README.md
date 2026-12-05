# Apple M6 Mac mini (32 GB) Local Voice Assistant + Qwen4-35B-A3B Benchmarks

Benchmarks and sanitized setup templates for running a 100% local 24/7 personal assistant on a 32 GB Apple M6 Mac mini:

- **LLM**: [Splash 1.7.6](https://github.com/incoai/splash) serving `unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_M` (with `RadixArk/Qwen4-35B-A3B-Dflash2` speculative decoding and vision) on `127.0.0.1:8000`
- **Local Voice (TTS + STT)**: [mlx-audio](https://github.com/Blaizzy/mlx-audio) serving `mlx-community/Qwen3-TTS-12Hz-0.6B-CustomVoice-8bit` (Korean voice `Sohee`) and `mlx-community/Qwen3-ASR-0.6B-8bit` on `127.0.0.1:8001`
- **Agent + 24/7 Cron + Discord**: [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) (`v0.23.6`, Python 3.14) supervised by macOS `launchd`

Everything installs in user space (`~/.local` and `~/.hermes`) with no Homebrew or `sudo` required (except `pmset` if you want to disable idle sleep).

---

## Test Machine

- **Hardware**: Mac mini (`Mac18,5`), Apple M6 (12-core CPU: 2 Super / 4 Performance / 6 Efficiency, 12-core Metal 4 GPU), **32 GB Unified Memory**
- **OS**: macOS 27.2.1
- **Stack**: Splash `1.7.6`, `mlx-audio 0.6.9` (`mlx-metal 0.32.5`), `hermes-agent v0.23.6`

---

## Measured Benchmark Numbers

Raw JSON is in [`benchmarks/results/m6-32gb-2026-12-05.json`](benchmarks/results/m6-32gb-2026-12-05.json). You can re-run the full suite on your own Mac with [`benchmarks/run_benchmark.py`](benchmarks/run_benchmark.py).

### 1. Context Scaling (Splash `1.7.6`, `Qwen4-35B-A3B UD-Q4_K_M`, `--max-memory 22G --max-context 64K`)

Measured with Splash resident and Hermes gateway idle (`swap_used = 0.00 MB`, `memory_pressure = normal`, `thermal_state = nominal`):

| Test | Input Tokens | TTFT | Prefill | Decode | Notes |
|---|---:|---:|---:|---:|---|
| Short Korean prompt | 47 | 0.76s | - | 70.0 tok/s | DFlash2 active |
| Tool call (JSON function) | 241 | 0.64s | - | 57.5 tok/s | Valid tool call |
| ~5.6K context (cold) | 5,577 | 3.42s | 1,629 tok/s | 66.7 tok/s | Needle extracted |
| ~5.6K context (KV cached) | 5,674 | 0.19s | - | 79.1 tok/s | Prefix cache hit |
| ~22K context (cold) | 22,137 | 14.45s | 1,532 tok/s | 63.5 tok/s | Needle extracted |
| ~22K context (KV cached) | 22,234 | 0.21s | - | 69.3 tok/s | Prefix cache hit |
| ~44K context (cold) | 44,217 | 19.62s | 2,253 tok/s | 67.1 tok/s | Needle extracted |
| ~44K context (KV cached) | 44,315 | 0.21s | - | 71.6 tok/s | Prefix cache hit |

### 2. The 32 GB Concurrent Memory Lesson (`--max-memory 22G` vs `18G`)

When `mlx_audio.server` also loaded both `Qwen3-TTS-0.6B-8bit` and `Qwen3-ASR-0.6B-8bit` (~3.5 GB combined) alongside desktop apps and Hermes:

- At **`--max-memory 22G`**: Splash `/status` flipped to `memory_pressure: warning` (system memory free dropped to `15%`, swap jumped to `1.48 GB`).
- Lowering Splash to **`--max-memory 18G`** (`--max-context 64K --max-concurrent-requests 2`):
  - `memory_pressure` returned to **`normal`**
  - System memory free rose to **`32-34%`**
  - Additional swap during 16-tool Hermes turns and 2x/3x concurrent bursts: **`0.00 MB`**
  - Real Hermes 16-tool multi-turn speed (9.7K-10.3K input): **`46.8 - 54.4 tok/s`** (`1.0-1.2s` cached TTFT)

### 3. Concurrent Sessions at `--max-memory 18G` (With Both Voice Models Resident)

Splash reports `139,264` resident KV tokens and a `32`-request HTTP queue capacity under `--max-memory 18G --max-context 64K --max-concurrent-requests 2`:

| Burst | Scheduling | Per-Request Decode | Aggregate Output | Wall Time | Pressure / Free RAM |
|---|---|---|---:|---:|---|
| **2x simultaneous** (200 tok each) | 2 parallel on GPU | 40.0 / 34.5 tok/s | 40.8 tok/s (400 tok) | 9.81s | `normal` / 32% |
| **3x simultaneous** (200 tok each) | 2 parallel + 1 queued | 51.7 / 37.1 / 59.4 tok/s | 65.2 tok/s (600 tok) | 9.21s | `normal` / 32% |

### 4. Local Korean Voice (`mlx_audio.server` on `:8001`)

| Task | Model | Audio Length | Latency | Speed |
|---|---|---:|---:|---:|
| TTS (warm) | `mlx-community/Qwen3-TTS-12Hz-0.6B-CustomVoice-8bit` (`Sohee`, `Korean`) | 6.96s | 2.13s | 3.27x realtime |
| STT (warm, under 18G LLM) | `mlx-community/Qwen3-ASR-0.6B-8bit` (`ko`) | 4.40s | 0.168s | 26.2x realtime |

Hermes automatically transcodes TTS output to 48 kHz mono OGG/Opus for Discord voice bubbles using `ffmpeg`, and verified `mlx_audio.server` logs showed all STT/TTS POSTs hitting `127.0.0.1:8001` with zero cloud OpenAI calls.

---

## Gotchas Worth Knowing Before You Copy This

1. **Port 8000 collision**: Both `splash serve` and `mlx_audio.server` default to port `8000`. Pin Splash to `8000` and `mlx_audio.server` to `8001`.
2. **Hermes `config.yaml` TTS language key**: For OpenAI-compatible Qwen3-TTS servers, Hermes `v0.23.6` reads `tts.openai.language: "Korean"` and maps it to `extra_body["lang_code"] = "Korean"`. Setting `lang_code` directly in `config.yaml` does not work. Also set `VOICE_TOOLS_OPENAI_KEY=local-mlx-audio` in `~/.hermes/.env` so the OpenAI client path activates locally.
3. **Discord silent drop**: Leaving `DISCORD_ALLOWED_USERS` empty in `~/.hermes/.env` makes Hermes fail closed (it connects to Discord and silently ignores every message). Put your numeric Discord user ID there, and turn on **Message Content Intent** and **Server Members Intent** in the Discord Developer Portal.
4. **macOS idle sleep breaks 24/7 daemons**: Default Mac mini `pmset` has `sleep 1` and `networkoversleep 0`, so the machine will go to sleep after ~10 minutes idle and drop Tailscale/Discord/cron. Run `sudo pmset -a sleep 0 disksleep 0 autorestart 1` for actual 24/7 operation.
5. **Qwen4 stray CJK tokens in Korean**: Under default prompts, Qwen4 occasionally slips a Chinese word into Korean output. Adding a one-line pure-Korean rule to `SOUL.md` stopped it in our checks.
6. **Hermes `v0.23.6` Python version**: Dependencies in `v0.23.6` `pyproject.toml` are pinned with `python_version >= '3.14'`. Install with `uv sync --frozen --python 3.14 --extra messaging --extra ddgs --extra uvloop` (and use Python 3.12 in a separate venv for `mlx-audio`).

---

## Quick Start

### 1. Install Splash 1.7.6 (user space, no sudo)

```zsh
mkdir -p ~/.local/bin ~/.local/opt/splash ~/Library/Logs/splash ~/Library/Logs/mlx-audio
cd /tmp
curl -fsSLO https://github.com/incoai/splash/releases/download/1.7.6/splash-1.7.6-arm64-macos26.tar.gz
curl -fsSLO https://github.com/incoai/splash/releases/download/1.7.6/splash-1.7.6-arm64-macos26.tar.gz.sha256
[ "$(awk '{print $1}' splash-1.7.6-arm64-macos26.tar.gz.sha256)" = "$(shasum -a 256 splash-1.7.6-arm64-macos26.tar.gz | awk '{print $1}')" ]
tar -xzf splash-1.7.6-arm64-macos26.tar.gz -C ~/.local/opt/splash
```

Create `~/.local/bin/splash` pointing to `~/.local/opt/splash/splash-1.7.6-arm64-macos26/python/bin/python3 -P -m install.launcher "$@"` (or install via `brew install incoai/tap/splash`).

### 2. Install `uv`, `mlx-audio`, and static `ffmpeg`

```zsh
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv python install 3.12 3.14

uv venv --python 3.12 ~/.local/opt/mlx-audio/venv
uv pip install --python ~/.local/opt/mlx-audio/venv/bin/python -U "mlx-audio[server]" static-ffmpeg
```

Symlink `ffmpeg` and `ffprobe` from `static_ffmpeg` into `~/.local/bin` (or `brew install ffmpeg`).

### 3. Install Hermes `v0.23.6` (no Xcode CLT required)

```zsh
mkdir -p ~/.hermes
curl -fsSL https://github.com/NousResearch/hermes-agent/tarball/v0.23.6 -o /tmp/hermes.tar.gz
mkdir -p /tmp/hermes-extract && tar -xzf /tmp/hermes.tar.gz -C /tmp/hermes-extract
mv /tmp/hermes-extract/NousResearch-hermes-agent-* ~/.hermes/hermes-agent
cd ~/.hermes/hermes-agent
UV_PROJECT_ENVIRONMENT="$HOME/.hermes/hermes-agent/venv" uv sync --frozen --python 3.14 --extra messaging --extra ddgs --extra uvloop
ln -sf ~/.hermes/hermes-agent/venv/bin/hermes ~/.local/bin/hermes
```

### 4. Apply Templates & Start 24/7 `launchd` Services

```zsh
cp templates/hermes/config.yaml.example ~/.hermes/config.yaml
cp templates/hermes/SOUL.md.example ~/.hermes/SOUL.md
./templates/scripts/install_launchd_templates.sh

launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/ai.local.splash.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/ai.local.mlx-audio.plist
hermes gateway install
```

Then connect Discord safely (without putting tokens in shell history):

```zsh
~/.local/bin/connect-discord.sh
```

And disable Mac mini idle sleep:

```zsh
sudo pmset -a sleep 0 disksleep 0 autorestart 1
```

### 5. Re-run the Benchmark on Your Own Mac

```zsh
python3 benchmarks/run_benchmark.py --output benchmarks/results/my-mac.json
```

---

## Honest Limitations

- Still rough around the edges on cold boot if your Discord bot starts before Splash finishes loading the 36 GB GGUF from SSD (~15s).
- `Qwen3-ASR-0.6B-8bit` is very fast (26x realtime) and accurate on normal Korean sentences, though niche foreign proper nouns can occasionally transcribe phonetically.
- Real-time full-duplex Discord voice channel calls (live VAD/barge-in) were intentionally left out here; this setup uses Discord voice messages (push-to-talk) + Opus voice bubble replies for stability.
- The single-script unified `18G` rerun was interrupted when the Mac mini hit macOS default idle sleep (`pmset sleep 1`) before `pmset` was changed; the JSON in `benchmarks/results/m6-32gb-2026-12-05.json` records the four verified runs captured right before sleep.

---

*Note: I built and tested this setup on real hardware with help from AI tools (Antigravity) for scripting the benchmark, checking Hermes/Splash internals, and drafting this README.*
