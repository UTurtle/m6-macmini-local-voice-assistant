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

Raw JSON files are in [`benchmarks/results/`](benchmarks/results/):
- [`m6-32gb-2026-12-06-repro-18g.json`](benchmarks/results/m6-32gb-2026-12-06-repro-18g.json): single-script clean reproduction run of [`benchmarks/run_benchmark.py`](benchmarks/run_benchmark.py) for `UD-Q4_K_M` at `--max-memory 18G` with both voice models resident (`0.0 MB` swap at every stage).
- [`m6-32gb-2026-12-06-q6kxl-22g.json`](benchmarks/results/m6-32gb-2026-12-06-q6kxl-22g.json): same script (`--skip-voice`) on `UD-Q6_K_XL` (52.21 GB) at `--max-memory 22G` (`0.0 MB` swap, 53% routed experts resident in RAM + 20.3 GiB PLE table streamed from SSD).
- [`m6-32gb-2026-12-05.json`](benchmarks/results/m6-32gb-2026-12-05.json): earlier `UD-Q4_K_M` `22G` vs `18G` tuning runs.

### 1. Side-by-Side Comparison: `UD-Q4_K_M` vs `UD-Q6_K_XL` on 32 GB M6

All runs used Splash `1.7.6`, `--max-context 64K --max-concurrent-requests 2`, DFlash2 draft enabled, and measured `0.0 MB` swap:

| Test | Input tok | `UD-Q4_K_M` (`22G`, solo) | `UD-Q4_K_M` (`18G`, +voice) | `UD-Q6_K_XL` (`22G`, solo) |
|---|---:|---|---|---|
| Download size | - | 35.18 GB | 35.18 GB | 52.21 GB |
| Routed experts in RAM | - | 72% (7,401 / 10,240) | streamed as needed | 53% (5,434 / 10,240) |
| PLE table on SSD | - | 10.7 GiB | 10.7 GiB | 20.3 GiB |
| Short Korean prompt | ~46 | 70.0 tok/s (0.76s TTFT) | 65.8 tok/s (0.74s TTFT) | 47.9 tok/s (0.93s TTFT) |
| Tool call (JSON) | 241 | 57.5 tok/s (0.64s TTFT) | 41.5 tok/s (1.25s TTFT) | 38.0 tok/s (1.45s TTFT) |
| ~5K cold | 5.1-5.6K | 66.7 tok/s (1,629 PP) | 46.7 tok/s (1,597 PP) | 40.9 tok/s (1,553 PP) |
| ~5K KV-cached | 5.2-5.7K | 79.1 tok/s (0.19s TTFT) | 63.3 tok/s (0.35s TTFT) | 57.5 tok/s (0.38s TTFT)* |
| ~20-22K cold | 20.2-22.1K | 63.5 tok/s (1,532 PP) | 47.3 tok/s (1,535 PP) | 50.0 tok/s (1,508 PP) |
| ~20-22K KV-cached | 20.3-22.2K | 69.3 tok/s (0.21s TTFT) | 52.2 tok/s (0.44s TTFT) | 58.4 tok/s (0.45s TTFT) |
| ~40-44K cold | 40.4-44.2K | 67.1 tok/s (2,253 PP) | 53.9 tok/s (2,401 PP) | 45.4 tok/s (2,354 PP) |
| ~40-44K KV-cached | 40.5-44.3K | 71.6 tok/s (0.21s TTFT) | 61.2 tok/s (0.42s TTFT) | 55.9 tok/s (0.47s TTFT) |
| 2x concurrent (200 tok ea) | - | - | **64.9 tok/s agg** (6.16s wall) | 41.4 tok/s agg (9.65s wall, serialized) |
| 3x concurrent (200 tok ea) | - | - | **62.7 tok/s agg** (9.57s wall) | 47.6 tok/s agg (12.60s wall) |
| Memory pressure / Free RAM | - | `normal` / 14-16% | `normal` / **31-41%** | `warning` / 15% |
| Swap used | - | `0.0 MB` | `0.0 MB` | `0.0 MB` |

*\*Note: On the `UD-Q6_K_XL` 5K cached turn, Qwen4 spent the full `max_tokens=140` budget inside reasoning tokens before emitting final text; all 5 other Q6 needle checks and all 6 Q4 18G needle checks extracted the exact code.*

**Takeaway on 4-bit vs 6-bit on 32 GB**:
- `UD-Q6_K_XL` (52.2 GB) does run on a 32 GB Mac mini with **0.0 MB swap** and still hits **45-58 tok/s** at 40K context thanks to Splash's SSD expert streaming (53% resident in RAM).
- However, `UD-Q6_K_XL` runs right on the edge (`memory_pressure: warning`, 15% free RAM), so Splash serializes 2x concurrent bursts (41.4 vs 64.9 tok/s aggregate on `UD-Q4_K_M` 18G).
- Interestingly, the occasional stray Chinese word in Korean output (`议程`) appeared in **both** `UD-Q4_K_M` and `UD-Q6_K_XL` when no Korean-only system prompt was set, pointing to base model behavior rather than a 4-bit quantization artifact.

### 2. Clean Single-Script Details (`--max-memory 18G` + Voice Resident)

Run command: `python3 benchmarks/run_benchmark.py --output benchmarks/results/m6-32gb-2026-12-06-repro-18g.json`

Across the entire run (before, after voice load, after 40K context, after 3x concurrent burst):
- **Swap used**: **`0.0 MB`** (`swap_delta_mb = 0.0`)
- **Splash memory pressure**: **`normal`** (system memory free: **`31% - 41%`**)
- **Thermal state**: **`nominal`**

| Test | Input Tokens | TTFT | Prefill | Decode | Notes |
|---|---:|---:|---:|---:|---|
| Short Korean prompt | 45 | 0.74s | - | 65.8 tok/s | DFlash2 active |
| Tool call (JSON function) | 241 | 1.25s | - | 41.5 tok/s | Valid tool call |
| ~5K context (cold) | 5,098 | 3.19s | 1,597 tok/s | 46.7 tok/s | Needle extracted |
| ~5K context (KV cached) | 5,191 | 0.35s | - | 63.3 tok/s | Needle extracted |
| ~20K context (cold) | 20,218 | 13.17s | 1,535 tok/s | 47.3 tok/s | Needle extracted |
| ~20K context (KV cached) | 20,325 | 0.44s | - | 52.2 tok/s | Needle extracted |
| ~40K context (cold) | 40,378 | 16.82s | 2,401 tok/s | 53.9 tok/s | Needle extracted |
| ~40K context (KV cached) | 40,475 | 0.42s | - | 61.2 tok/s | Needle extracted |

### 3. Concurrent Sessions (`--max-memory 18G --max-context 64K --max-concurrent-requests 2`)

Splash reports `139,264` resident KV tokens and a `32`-request HTTP queue capacity:

| Burst | Scheduling | Per-Request Decode | Aggregate Output | Wall Time | Swap / Pressure / Free RAM |
|---|---|---|---:|---:|---|
| **2x simultaneous** (200 tok each) | 2 parallel on GPU | 38.3 / 41.0 tok/s (TTFT 0.46s / 1.27s) | **64.9 tok/s** (400 tok) | 6.16s | `0.0 MB` / `normal` / 35% |
| **3x simultaneous** (200 tok each) | 2 parallel + 1 queued | 50.2 / 33.2 / 53.3 tok/s (TTFT 1.24s / 0.64s / 5.82s) | **62.7 tok/s** (600 tok) | 9.57s | `0.0 MB` / `normal` / 35% |

### 4. Local Korean Voice (`mlx_audio.server` on `:8001`, Co-Resident with 18G LLM)

| Task | Model | Audio Length | Latency | Speed |
|---|---|---:|---:|---:|
| TTS (warm) | `mlx-community/Qwen3-TTS-12Hz-0.6B-CustomVoice-8bit` (`Sohee`, `Korean`) | 6.48s | 1.91s | **3.40x realtime** |
| STT (warm) | `mlx-community/Qwen3-ASR-0.6B-8bit` (`ko`) | 6.48s | 0.20s | **32.26x realtime** |

Hermes automatically transcodes TTS output to 48 kHz mono OGG/Opus for Discord voice bubbles using `ffmpeg`, and `mlx_audio.server` logs confirmed all STT/TTS POSTs hit `127.0.0.1:8001` with zero cloud OpenAI calls.

### 5. Why `--max-memory 18G` Instead of `22G` on 32 GB Unified Memory

- At **`--max-memory 22G`** without voice loaded, decode was higher (`63.5 - 79.1 tok/s`, cached TTFT `0.19 - 0.21s` up to 44K tokens, `0.0 MB` swap).
- Once `mlx_audio.server` also loaded both 0.6B voice models (~3.5 GB) alongside desktop apps and Hermes, `22G` pushed Splash `/status` into `memory_pressure: warning` (`15%` free RAM, `1.48 GB` swap).
- Dropping Splash to **`--max-memory 18G`** kept `memory_pressure: normal`, `31% - 41%` free RAM, and `0.0 MB` swap across 40K context + 3x concurrent bursts + live Hermes 16-tool turns (`46.8 - 54.4 tok/s`).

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
- Without `sudo pmset -a sleep 0 disksleep 0 autorestart 1`, the Mac mini sleeps after ~10 minutes idle and drops remote/background connections until woken.

---

*Note: I built and tested this setup on real hardware with help from AI tools (Antigravity) for scripting the benchmark, checking Hermes/Splash internals, and drafting this README.*
