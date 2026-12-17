import 'package:flutter/foundation.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:speech_to_text/speech_recognition_error.dart';
import 'package:speech_to_text/speech_recognition_result.dart';
import 'package:speech_to_text/speech_to_text.dart';

/// Abstraction over platform Speech-to-Text and Text-to-Speech services.
abstract class VoiceService {
  Future<bool> initialize({
    required ValueChanged<bool> onListeningChanged,
    required ValueChanged<String> onError,
  });

  Future<void> startListening({
    required void Function(String words, bool isFinal) onResult,
  });

  Future<void> stopListening();

  Future<void> speak(String text);

  Future<void> stopSpeaking();

  void dispose();
}

class DeviceVoiceService implements VoiceService {
  DeviceVoiceService({
    SpeechToText? speechToText,
    FlutterTts? flutterTts,
  })  : _speech = speechToText ?? SpeechToText(),
        _tts = flutterTts ?? FlutterTts();

  final SpeechToText _speech;
  final FlutterTts _tts;

  ValueChanged<bool>? _onListeningChanged;
  ValueChanged<String>? _onError;
  String? _spanishLocaleId;

  @override
  Future<bool> initialize({
    required ValueChanged<bool> onListeningChanged,
    required ValueChanged<String> onError,
  }) async {
    _onListeningChanged = onListeningChanged;
    _onError = onError;

    try {
      await _tts.setLanguage('es-ES');
      await _tts.setSpeechRate(0.5);
      await _tts.awaitSpeakCompletion(true);
    } catch (_) {
      // Continuar incluso si TTS usa configuración por defecto
    }

    final enabled = await _speech.initialize(
      onStatus: _handleSpeechStatus,
      onError: _handleSpeechError,
    );

    if (enabled) {
      try {
        final locales = await _speech.locales();
        for (final locale in locales) {
          if (locale.localeId.toLowerCase().startsWith('es')) {
            _spanishLocaleId = locale.localeId;
            break;
          }
        }
      } catch (_) {
        _spanishLocaleId = null;
      }
    }

    return enabled;
  }

  void _handleSpeechStatus(String status) {
    if (status == 'listening') {
      _onListeningChanged?.call(true);
    } else if (status == 'notListening' || status == 'done') {
      _onListeningChanged?.call(false);
    }
  }

  void _handleSpeechError(SpeechRecognitionError error) {
    _onListeningChanged?.call(false);
    _onError?.call(error.errorMsg);
  }

  @override
  Future<void> startListening({
    required void Function(String words, bool isFinal) onResult,
  }) async {
    await stopSpeaking();
    await _speech.listen(
      onResult: (SpeechRecognitionResult result) {
        onResult(result.recognizedWords.trim(), result.finalResult);
      },
      listenOptions: SpeechListenOptions(
        localeId: _spanishLocaleId,
        listenFor: const Duration(seconds: 20),
        pauseFor: const Duration(seconds: 3),
        listenMode: ListenMode.confirmation,
        partialResults: true,
      ),
    );
  }

  @override
  Future<void> stopListening() async {
    await _speech.stop();
  }

  @override
  Future<void> speak(String text) async {
    if (text.trim().isEmpty) return;
    await _tts.speak(text);
  }

  @override
  Future<void> stopSpeaking() async {
    await _tts.stop();
  }

  @override
  void dispose() {
    _speech.stop();
    _tts.stop();
  }
}
