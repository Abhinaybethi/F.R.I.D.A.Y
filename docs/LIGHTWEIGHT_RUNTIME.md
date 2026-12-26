# Lightweight runtime for shared Windows laptops

The default configuration is tuned conservatively for a 16 GB RAM laptop.
No extra agent framework, Docker, VM, vision model, or browser is installed by
this change. Existing permissions and dry-run settings are not relaxed.

## Voice or text controls

- `resource status`: show the selected resource mode and sampled CPU/available RAM.
- `switch to developer mode`: default interactive mode, subject to pressure checks.
- `switch to agent mode`: opt into the same conservative resource admission policy
  for complex work. It does not enable new tools or unlimited concurrent jobs.
- `switch to gaming mode`: defer new model inference and automatic live research.
- `switch to entertainment mode`: same conservative deferral; return to wake-gated
  standby when wake-word gating is enabled.
- `switch to developer mode`: resume expensive tasks when resources are available.

A deferred request is **not** silently queued or reported as completed; retry it
when ready. Local deterministic commands, confirmation, session controls and
time queries remain available. Explicit application/browser actions still follow
the existing permission checks and may open visible windows.

## Resource policy

`resources.enabled` toggles the governor. `min_available_mb: 3072` and
`max_cpu_percent: 85` are initial, configurable admission thresholds rather than
hard OS limits. Missing or invalid telemetry defers expensive work. CPU sampling
uses nonblocking psutil measurements and can be less accurate on the first call.
There is no continuous utilization polling and no GPU/VRAM measurement.

With `resources.lazy_model_start: true`, Friday waits until a permitted reasoning
request to start its configured local llama.cpp server. With NVIDIA configured, a successful hosted request does not start the local fallback; only a failed hosted request can trigger it, subject to the resource policy. Existing external servers
are never stopped, restarted, or reconfigured. The existing `auto_start` config
and `FRIDAY_SKIP_LLAMACPP_STARTUP` override still apply. An owned server is reclaimed
after 90 idle seconds (configurable) or when a turn ends in restricted mode or
under resource pressure; it can start again on an admitted request. This can
increase the first response latency after idle.

RAG auto-ingestion is deferred from startup to the first retrieval that needs it.
The primary TTS engine is loaded as before, while its fallback is loaded only
when necessary, including WAV synthesis in the web dashboard. CPU speech recognition uses three configured workers; spawned
llama.cpp uses four CPU inference threads. The existing automatic CUDA selection is preserved; set voice.stt.device to cpu with int8 if GPU VRAM must be reserved for games. These are not process-wide CPU quotas,
and do not change an externally provided model server.

## Validation and limits

Use `python -m pytest tests/test_resource_governor.py` to check deterministic
admission, resource controls, manual-mode transitions and model lifecycle.
Run the existing test suite in a Windows environment with project model assets
and audio hardware for physical voice verification.

This increment does not implement game detection, a virtual desktop, headless
computer-use/browser automation, autonomous background task execution, GPU
profiling, or preemption of an inference request that has already started.
The original always-listening speech pipeline still runs if the optional local wake model is absent. See [Wake-word setup](WAKE_WORD.md) for the CPU prefilter and [background research](BACKGROUND_RESEARCH.md) for the bounded research worker.
Measure actual game frame rates, RAM, CPU, VRAM and latency on the target laptop
before claiming a performance improvement.

## Integration checkpoint validation

Compared 50 existing test files on the 6dbe857 checkpoint with the integrated runtime, plus the new resource suite. The Linux test harness blocked IPv4/IPv6 network sockets at the kernel and substituted unavailable physical audio hardware (no telemetry, live requests, microphone, GPU or Windows desktop actions). Baseline: 816 passed, 15 failed, 5 skipped. Integrated: 844 passed, 15 failed, 5 skipped. Identical failing test IDs; 28 additional passing cases. Changed Python files compile. Existing skill files containing Markdown front matter despite their .py extension are outside this change.

## Pro runtime increment

Hosted reasoning and live research have a separate 1536 MB / 90% CPU admission budget; local inference, local fallback, RAG and image generation retain the 3072 MB / 85% CPU floor. Gaming and entertainment modes allow explicit hosted chat but defer research and local inference. The resource values are admission thresholds, not system quotas or measured guarantees.
