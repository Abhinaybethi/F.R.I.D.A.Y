# Pro runtime validation

Base: GitHub integration checkpoint `fbad7d99c9a6c2742ded99cf1649db6b23d510d5`.

## Regression comparison

The same 53 existing test files were run before and after integration; three additional test modules were included after the changes. Tests ran in Linux with physical audio substituted and a kernel-level restriction blocking Internet sockets, including child processes, so no live website, hosted inference, microphone, GPU or Windows desktop integration is claimed.

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Base | 925 | 15 | 5 |
| Pro runtime | 948 | 15 | 5 |

The 15 failing test IDs are identical, including pre-existing Windows desktop action, confirmation/UX, and offline network checks. There are 23 additional passing tests and no new failing IDs in the selected suite. All runtime Python modules now compile; previously seven Markdown guides were stored with `.py` extensions.

Focused coverage includes wake prefilter match/reject, preserving one-shot commands, lazy Whisper and release at standby, local model fallback on detector errors, bounded utterance capture, archive validation, dashboard standby gating, hosted vs local resource budgets, read-only screen context with permission enforcement, RAG source exclusions, and durable background job lifecycle with mocked providers.

## Remaining acceptance gates

- Install the optional wake model and package, test physical microphone accuracy in quiet and during media playback, and measure actual standby CPU/RAM/VRAM on the target Windows laptop.
- Verify local/hosted model behavior and actual background research connectivity with the intended providers.
- Resolve existing confirmation/UX, Windows actions and network-related failures before claiming complete certification.
- Screen context is foreground window metadata, not general visual perception.
- Background research is the only autonomous worker; coding and general desktop/browser agents are not implemented here.
