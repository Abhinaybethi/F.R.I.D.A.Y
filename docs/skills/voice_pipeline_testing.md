---
name: voice-pipeline-testing
description: Voice pipeline testing, STT/TTS testing, wake word detection, audio pipeline verification, and hands-free mode testing.
version: "1.0.0"
category: voice
---

# F.R.I.D.A.Y. Voice Pipeline Testing Skill

## Activation Criteria
- User wants to test voice pipeline components (STT, TTS, VAD)
- User needs to verify wake word detection accuracy
- User wants to test audio capture and transcription quality
- User needs to verify TTS synthesis and playback
- User wants to test hands-free mode or hands-free configuration

## When to Use
- Testing speech-to-text accuracy with different audio inputs
- Verifying wake word detection sensitivity
- Testing text-to-speech synthesis and playback
- Debugging audio pipeline issues
- Verifying hands-free mode configuration
- Performance testing of audio pipeline latency

## Step-by-Step Workflow
1. Receive voice testing request from user
2. Identify testing target (STT, TTS, VAD, wake word, hands-free)
3. Execute appropriate test suite
4. Analyze results and report findings
5. Suggest fixes for any failures found

## Relevant Repository Modules
- friday/voice/speech_to_text.py - Speech-to-text implementation
- friday/voice/text_to_speech.py - Text-to-speech implementation
- friday/voice/wake_word.py - Wake word detection
- friday/core/wake_word.py - Wake word listener
- friday/voice/audio_hub.py - Audio hub
- friday/voice/speech_evidence.py - Utterance evidence analysis
- friday/voice/session_manager.py - Voice session management
- friday/voice/state_machine.py - Voice state machine
- config.yaml - voice, stt, tts, listening, hands_free sections

## Boundary Constraints
- Never record audio without explicit user consent
- Do not store audio recordings without user permission
- Respect wake_word_required setting
- Do not modify audio devices without user consent
- Keep audio recordings temporary and delete after processing

## Required Tests and Verification
- Run python -m pytest tests/test_local_stt.py -q --tb=short
- Run python -m pytest tests/test_local_tts.py -q --tb=short
- Run python -m pytest tests/test_tts.py -q --tb=short
- Run python -m pytest tests/test_tts_wav.py -q --tb=short
- Run python -m pytest tests/test_stt_accuracy.py -q --tb=short
- Run python -m pytest tests/test_vad_capture.py -q --tb=short
- Run python -m pytest tests/test_voice_pipeline.py -q --tb=short
- Run python -m pytest tests/test_voice_flow.py -q --tb=short
- Run python -m pytest tests/test_voice_architecture.py -q --tb=short
- Run python -m pytest tests/test_voice_action_execution.py -q --tb=short
- Run python -m pytest tests/test_wake_word.py -q --tb=short (if exists)
- Run python -m pytest tests/test_voice_response.py -q --tb=short

## Failure Handling
- If STT unavailable, report microphone/audio subsystem status
- If TTS unavailable, report TTS engine status
- If wake word detection fails, suggest sensitivity adjustment
- If audio device unavailable, report device status
- If hands-free unavailable, report configuration status
