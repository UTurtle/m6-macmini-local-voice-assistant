#!/usr/bin/env python3
"""Reproducible local benchmark for Apple Silicon Mac + Splash + mlx-audio.

Measures:
1. Local voice round-trip (mlx_audio.server TTS -> ASR) kept resident in RAM.
2. LLM short turn, tool-calling JSON accuracy, and context scaling (cold + KV-cached).
3. 2x and 3x concurrent streaming sessions.
4. System memory free %, swap usage, Splash memory pressure, and thermal state.

Outputs sanitized JSON (hardware specs + metrics only; no hostname, serial, user, or IP).
"""

from __future__ import annotations

import argparse
import concurrent.futures
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
import urllib.request
import uuid


def _run_cmd(cmd: list[str]) -> str:
    try:
        return subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return ""


def get_sanitized_hardware() -> dict:
    """Collect public hardware specs only (never serial number, hostname, or user)."""
    hw = _run_cmd(["system_profiler", "SPHardwareDataType"])
    disp = _run_cmd(["system_profiler", "SPDisplaysDataType"])
    os_ver = _run_cmd(["sw_vers", "-productVersion"])

    def grab(text: str, key: str) -> str:
        m = re.search(rf"^\s*{re.escape(key)}:\s*(.+)$", text, flags=re.MULTILINE)
        return m.group(1).strip() if m else "unknown"

    return {
        "model_name": grab(hw, "Model Name"),
        "model_identifier": grab(hw, "Model Identifier"),
        "chip": grab(hw, "Chip"),
        "cpu_cores": grab(hw, "Total Number of Cores"),
        "gpu_cores": grab(disp, "Total Number of Cores"),
        "metal_support": grab(disp, "Metal Support"),
        "unified_memory": grab(hw, "Memory"),
        "macos_version": os_ver or "unknown",
    }


def get_json(url: str, timeout: float = 10.0) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def parse_swap_mb(swap_line: str) -> dict:
    def extract(field: str) -> float | None:
        m = re.search(rf"{field}\s*=\s*([0-9.]+)M", swap_line)
        return float(m.group(1)) if m else None

    return {
        "raw": swap_line,
        "total_mb": extract("total"),
        "used_mb": extract("used"),
        "free_mb": extract("free"),
    }


def get_telemetry(splash_url: str) -> dict:
    swap_raw = _run_cmd(["sysctl", "-n", "vm.swapusage"])
    mp_raw = _run_cmd(["memory_pressure"])
    free_match = re.search(r"free percentage:\s*(\d+)%", mp_raw, flags=re.IGNORECASE)
    splash_status = {}
    try:
        st = get_json(f"{splash_url}/status")
        budget = (st.get("memory_plan") or {}).get("budget") or {}
        splash_status = {
            "ready": st.get("ready"),
            "maximum_context_tokens": st.get("maximum_context_tokens"),
            "memory_pressure": st.get("memory_pressure"),
            "thermal_state": st.get("thermal_state"),
            "configured_memory_limit_gb": round(
                budget.get("configured_memory_limit_bytes", 0) / (1024**3), 2
            )
            if budget.get("configured_memory_limit_bytes")
            else None,
            "concurrent_requests_cap": budget.get("concurrent_requests"),
            "kv_capacity_tokens": budget.get("kv_capacity_tokens"),
        }
    except Exception as exc:
        splash_status = {"error": str(exc)}

    return {
        "swap": parse_swap_mb(swap_raw),
        "system_memory_free_pct": int(free_match.group(1)) if free_match else None,
        "splash": splash_status,
    }


def stream_chat(
    splash_url: str,
    model: str,
    messages: list[dict],
    max_tokens: int = 160,
    tools: list[dict] | None = None,
    temperature: float = 0.2,
) -> dict:
    payload: dict = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if tools:
        payload["tools"] = tools

    req = urllib.request.Request(
        f"{splash_url}/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    ttft = None
    content_parts: list[str] = []
    tool_calls: list[dict] = []
    usage: dict = {}
    with urllib.request.urlopen(req, timeout=300) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            body = line[5:].strip()
            if body == "[DONE]":
                break
            chunk = json.loads(body)
            if chunk.get("usage"):
                usage = chunk["usage"]
            choices = chunk.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}
            text = delta.get("content") or delta.get("reasoning_content") or ""
            tc = delta.get("tool_calls")
            if (text or tc) and ttft is None:
                ttft = time.perf_counter() - t0
            if delta.get("content"):
                content_parts.append(delta["content"])
            if tc:
                tool_calls.extend(tc)

    total = time.perf_counter() - t0
    ttft_val = ttft if ttft is not None else total
    gen_s = max(total - ttft_val, 1e-6)
    pt = int(usage.get("prompt_tokens") or 0)
    ct = int(usage.get("completion_tokens") or 0)
    content = "".join(content_parts)
    return {
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "ttft_s": round(ttft_val, 3),
        "total_s": round(total, 3),
        "prefill_tok_s": round(pt / max(ttft_val, 1e-6), 1) if pt else None,
        "decode_tok_s": round(ct / gen_s, 1) if ct else None,
        "has_tool_call": bool(tool_calls),
        "content_preview": content[:140],
    }


def _wav_duration_s(wav_path: Path) -> float | None:
    import wave

    try:
        with wave.open(str(wav_path), "rb") as w:
            return round(w.getnframes() / float(w.getframerate()), 3)
    except Exception:
        return None


def bench_voice(
    audio_url: str,
    tts_model: str,
    asr_model: str,
    voice: str,
    lang_code: str,
    stt_lang: str,
    text: str,
) -> dict:
    # 1. Warmup TTS + ASR once, then measure warm pass
    results = {}
    with tempfile.TemporaryDirectory() as tmpdir:
        wav_path = Path(tmpdir) / "tts_sample.wav"
        for phase in ("warmup", "measured"):
            t0 = time.perf_counter()
            req = urllib.request.Request(
                f"{audio_url}/v1/audio/speech",
                data=json.dumps(
                    {
                        "model": tts_model,
                        "input": text,
                        "voice": voice,
                        "lang_code": lang_code,
                        "response_format": "wav",
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=120) as r:
                wav_bytes = r.read()
            tts_s = time.perf_counter() - t0
            wav_path.write_bytes(wav_bytes)
            dur_s = _wav_duration_s(wav_path)

            # Multipart POST to /v1/audio/transcriptions (stdlib only)
            boundary = f"----bench{uuid.uuid4().hex}"
            parts = [
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n{asr_model}\r\n".encode(),
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"language\"\r\n\r\n{stt_lang}\r\n".encode(),
                (
                    f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                    f"filename=\"tts_sample.wav\"\r\nContent-Type: audio/wav\r\n\r\n"
                ).encode()
                + wav_bytes
                + b"\r\n",
                f"--{boundary}--\r\n".encode(),
            ]
            body = b"".join(parts)
            t1 = time.perf_counter()
            asr_req = urllib.request.Request(
                f"{audio_url}/v1/audio/transcriptions",
                data=body,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            )
            with urllib.request.urlopen(asr_req, timeout=120) as r:
                asr_resp = json.loads(r.read().decode("utf-8"))
            stt_s = time.perf_counter() - t1
            transcript = (asr_resp.get("text") or "").strip()

            results[phase] = {
                "audio_duration_s": dur_s,
                "wav_bytes": len(wav_bytes),
                "tts_time_s": round(tts_s, 3),
                "tts_rtf": round(tts_s / dur_s, 3) if dur_s else None,
                "tts_x_realtime": round(dur_s / tts_s, 2) if dur_s and tts_s > 0 else None,
                "stt_time_s": round(stt_s, 3),
                "stt_rtf": round(stt_s / dur_s, 3) if dur_s else None,
                "stt_x_realtime": round(dur_s / stt_s, 2) if dur_s and stt_s > 0 else None,
                "transcript": transcript,
            }

    return {
        "tts_model": tts_model,
        "asr_model": asr_model,
        "voice": voice,
        "lang_code": lang_code,
        "input_text": text,
        **results,
    }


def bench_concurrent(splash_url: str, model: str, prompts: list[str], max_tokens: int = 200) -> dict:
    t0 = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(prompts)) as ex:
        futs = [
            ex.submit(
                stream_chat,
                splash_url,
                model,
                [{"role": "user", "content": p}],
                max_tokens,
                None,
                0.3,
            )
            for p in prompts
        ]
        reqs = [f.result() for f in futs]
    wall_s = time.perf_counter() - t0
    total_out = sum(r["completion_tokens"] for r in reqs)
    return {
        "concurrency": len(prompts),
        "wall_s": round(wall_s, 3),
        "total_out_tokens": total_out,
        "aggregate_tok_s": round(total_out / max(wall_s, 1e-6), 1),
        "requests": [
            {
                "index": i + 1,
                "prompt_tokens": r["prompt_tokens"],
                "completion_tokens": r["completion_tokens"],
                "ttft_s": r["ttft_s"],
                "total_s": r["total_s"],
                "decode_tok_s": r["decode_tok_s"],
            }
            for i, r in enumerate(reqs)
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Splash + mlx-audio on Apple Silicon")
    parser.add_argument("--splash-url", default="http://127.0.0.1:8000")
    parser.add_argument("--audio-url", default="http://127.0.0.1:8001")
    parser.add_argument("--skip-voice", action="store_true")
    parser.add_argument(
        "--tts-model", default="mlx-community/Qwen3-TTS-12Hz-0.6B-CustomVoice-8bit"
    )
    parser.add_argument("--asr-model", default="mlx-community/Qwen3-ASR-0.6B-8bit")
    parser.add_argument("--voice", default="Sohee")
    parser.add_argument("--lang-code", default="Korean")
    parser.add_argument("--stt-lang", default="ko")
    parser.add_argument("--output", default="", help="Optional path to write JSON report")
    args = parser.parse_args()

    models = get_json(f"{args.splash_url}/v1/models")
    model_id = models["data"][0]["id"]

    report: dict = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "hardware": get_sanitized_hardware(),
        "model_id": model_id,
        "telemetry": {"before": get_telemetry(args.splash_url)},
    }

    # 1. Voice round-trip first so both 0.6B models stay resident during LLM suite
    if not args.skip_voice:
        report["voice"] = bench_voice(
            args.audio_url,
            args.tts_model,
            args.asr_model,
            args.voice,
            args.lang_code,
            args.stt_lang,
            "오늘 오전 아홉 시 회의와 오후 두 시 자료 정리 일정을 확인했습니다.",
        )
        report["telemetry"]["after_voice"] = get_telemetry(args.splash_url)

    # 2. Short turn & tool calling
    report["short_ko"] = stream_chat(
        args.splash_url,
        model_id,
        [{"role": "user", "content": "로컬 1인 비서 아침 브리핑 형식을 한국어로 3줄만 제안해 주세요."}],
        max_tokens=160,
    )

    tools = [
        {
            "type": "function",
            "function": {
                "name": "create_cron_briefing",
                "description": "Register a daily briefing schedule.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "time_kst": {"type": "string"},
                        "channel": {"type": "string"},
                        "summary_mode": {"type": "string", "enum": ["brief", "detailed"]},
                    },
                    "required": ["time_kst", "channel", "summary_mode"],
                },
            },
        }
    ]
    report["tool_call"] = stream_chat(
        args.splash_url,
        model_id,
        [
            {
                "role": "user",
                "content": "매일 오전 8시 30분에 discord 채널로 brief 모드 브리핑을 등록해 줘.",
            }
        ],
        max_tokens=180,
        tools=tools,
    )

    # 3. Context scaling (~5.6K, ~22K, ~44K) cold + KV-cached follow-up
    unit = (
        "주간 업무 회의록 요약: 일정 점검, 자료 조사 결과, 문서 초안 검수, 리스크 대응 항목을 "
        "순차적으로 확인합니다. 담당자 배정과 마감일 추적이 핵심입니다.\n"
    )
    needle = "BENCH-M6-2026-OK"
    ctx_results = {}
    for label, repeats in [("5k", 120), ("22k", 480), ("44k", 960)]:
        doc = (unit * repeats) + (
            f"\n[고유코드: {needle}] 위 문서의 고유코드를 먼저 적고, 2문장으로 핵심을 요약하세요."
        )
        cold = stream_chat(
            args.splash_url, model_id, [{"role": "user", "content": doc}], max_tokens=140
        )
        cached = stream_chat(
            args.splash_url,
            model_id,
            [
                {"role": "user", "content": doc},
                {"role": "assistant", "content": cold["content_preview"] or f"고유코드: {needle}"},
                {
                    "role": "user",
                    "content": "방금 고유코드만 한 줄로 다시 적고 액션 아이템 2개를 적어주세요.",
                },
            ],
            max_tokens=140,
        )
        ctx_results[label] = {
            "cold": cold,
            "cold_needle_found": needle in cold["content_preview"],
            "cached": cached,
            "cached_needle_found": needle in cached["content_preview"],
        }
    report["context_scaling"] = ctx_results
    report["telemetry"]["after_context_44k"] = get_telemetry(args.splash_url)

    # 4. Concurrent sessions (2x parallel, 3x with 1 queued)
    report["concurrent_2x"] = bench_concurrent(
        args.splash_url,
        model_id,
        [
            "세션 1: 오늘 업무 우선순위를 정하는 3단계 체크리스트를 한국어로 정리해 주세요.",
            "세션 2: 로컬 LLM 서버를 24시간 운영할 때 점검할 항목 5가지를 한국어로 정리해 주세요.",
        ],
        max_tokens=200,
    )
    report["concurrent_3x"] = bench_concurrent(
        args.splash_url,
        model_id,
        [
            "세션 A: 주간 회의록 템플릿을 한국어 마크다운으로 작성해 주세요.",
            "세션 B: 아침 5분 루틴 아이디어 5가지를 한국어로 제안해 주세요.",
            "세션 C: 문서 요약 시 빠뜨리면 안 되는 4가지 항목을 한국어로 설명해 주세요.",
        ],
        max_tokens=200,
    )
    report["telemetry"]["after_concurrent_3x"] = get_telemetry(args.splash_url)

    # Compute swap delta across the entire run
    s0 = report["telemetry"]["before"]["swap"]["used_mb"]
    s1 = report["telemetry"]["after_concurrent_3x"]["swap"]["used_mb"]
    report["swap_delta_mb"] = round(s1 - s0, 2) if s0 is not None and s1 is not None else None

    out_text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(out_text + "\n", encoding="utf-8")
    print(out_text)


if __name__ == "__main__":
    main()
