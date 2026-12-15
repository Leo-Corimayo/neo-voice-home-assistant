import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:http/http.dart' as http;
import 'package:speech_to_text/speech_to_text.dart';

const String _apiBaseUrl = String.fromEnvironment(
  'API_BASE_URL',
  defaultValue: 'http://10.0.2.2:5000',
);

class HomePage extends StatefulWidget {
  const HomePage({super.key});

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  final SpeechToText _speechToText = SpeechToText();
  final FlutterTts _flutterTts = FlutterTts();

  bool _speechEnabled = false;
  bool _isListening = false;
  bool _isSending = false;
  String _wordsSpoken = "";
  String _statusMessage = "Toca el micrófono para hablar con NEO";

  @override
  void initState() {
    super.initState();
    _initSpeech();
  }

  Future<void> _initSpeech() async {
    try {
      final enabled = await _speechToText.initialize();
      if (!mounted) return;
      setState(() {
        _speechEnabled = enabled;
        if (!enabled) {
          _statusMessage = "Reconocimiento de voz no disponible";
        }
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _speechEnabled = false;
        _statusMessage = "Permiso de micrófono requerido";
      });
    }
  }

  Future<void> _hablarTexto(String texto) async {
    await _flutterTts.speak(texto);
  }

  Future<void> enviarPregunta(String pregunta) async {
    if (_isSending || pregunta.trim().isEmpty) return;

    setState(() {
      _isSending = true;
      _statusMessage = "Procesando: \"$pregunta\"";
    });

    final url = Uri.parse('$_apiBaseUrl/api');

    try {
      final response = await http
          .post(
            url,
            headers: {"Content-Type": "application/json"},
            body: jsonEncode({"text": pregunta}),
          )
          .timeout(const Duration(seconds: 15));

      if (!mounted) return;

      if (response.statusCode == 200) {
        final data = jsonDecode(response.body) as Map<String, dynamic>;
        final respuesta = (data['response'] ?? '').toString();
        setState(() {
          _statusMessage = respuesta;
        });
        if (respuesta.isNotEmpty) {
          await _hablarTexto(respuesta);
        }
      } else {
        setState(() {
          _statusMessage = "Error del servidor (${response.statusCode})";
        });
      }
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _statusMessage = "No se pudo conectar con $_apiBaseUrl";
      });
    } finally {
      if (mounted) {
        setState(() {
          _isSending = false;
        });
      }
    }
  }

  Future<void> _startListening() async {
    if (!_speechEnabled || _isSending) return;
    setState(() {
      _isListening = true;
      _wordsSpoken = "";
      _statusMessage = "Escuchando...";
    });
    await _speechToText.listen(onResult: _onSpeechResult);
  }

  void _onSpeechResult(dynamic result) {
    final recognized = (result.recognizedWords ?? '').toString().trim();
    final confidence = (result.confidence ?? 0.0) as double;
    final isFinal = (result.finalResult ?? false) as bool;

    setState(() {
      _wordsSpoken = recognized;
    });

    if (recognized.isNotEmpty && (isFinal || confidence > 0.8)) {
      _stopListening();
      enviarPregunta(recognized);
    }
  }

  Future<void> _stopListening() async {
    await _speechToText.stop();
    if (!mounted) return;
    setState(() {
      _isListening = false;
    });
  }

  @override
  void dispose() {
    _speechToText.stop();
    _flutterTts.stop();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Stack(
        children: [
          Container(
            decoration: BoxDecoration(
              gradient: LinearGradient(
                colors: [
                  const Color.fromARGB(135, 69, 31, 165).withValues(alpha: 0.8),
                  const Color.fromARGB(135, 69, 31, 165),
                  const Color.fromARGB(255, 96, 62, 199),
                ],
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
              ),
            ),
          ),
          if (_isListening)
            Container(
              color: Colors.black.withValues(alpha: 0.4),
            ),
          Positioned(
            top: 56,
            left: 24,
            right: 24,
            child: Column(
              children: [
                const Text(
                  'Asistente NEO',
                  style: TextStyle(
                    fontFamily: 'RobotoMono',
                    fontSize: 36,
                    fontWeight: FontWeight.bold,
                    color: Colors.white,
                    shadows: [
                      Shadow(
                        blurRadius: 10,
                        color: Colors.black,
                        offset: Offset(0, 0),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 12),
                Text(
                  _wordsSpoken.isNotEmpty ? _wordsSpoken : _statusMessage,
                  textAlign: TextAlign.center,
                  maxLines: 3,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    fontFamily: 'RobotoMono',
                    fontSize: 16,
                    color: Colors.white,
                    shadows: [
                      Shadow(
                        blurRadius: 5,
                        color: Colors.purpleAccent,
                        offset: Offset(0, 0),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          Center(
            child: CircleAvatar(
              radius: 100,
              backgroundColor: Colors.white.withValues(alpha: 0.9),
              child: IconButton(
                icon: Icon(
                  _isListening ? Icons.mic : Icons.mic_off,
                  color: const Color.fromARGB(255, 66, 48, 135),
                  size: 66,
                ),
                onPressed: () {
                  if (_isListening) {
                    _stopListening();
                  } else {
                    _startListening();
                  }
                },
              ),
            ),
          ),
        ],
      ),
    );
  }
}
