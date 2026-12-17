import 'package:material_ui/material_ui.dart';
import 'package:neo_assistant/models/assistant_models.dart';
import 'package:neo_assistant/services/neo_api_client.dart';
import 'package:neo_assistant/services/voice_service.dart';

class HomePage extends StatefulWidget {
  const HomePage({
    super.key,
    this.apiClient,
    this.voiceService,
  });

  final NeoApiClient? apiClient;
  final VoiceService? voiceService;

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  late final NeoApiClient _apiClient;
  late final VoiceService _voiceService;
  late final bool _ownsApiClient;
  late final bool _ownsVoiceService;

  final TextEditingController _textController = TextEditingController();
  final ScrollController _scrollController = ScrollController();
  final List<ConversationEntry> _entries = <ConversationEntry>[];
  late final String _sessionId;

  bool _speechEnabled = false;
  bool _isListening = false;
  bool _isSending = false;
  bool? _backendHealthy;
  String _wordsSpoken = '';
  String _statusMessage = 'Toca el micrófono o escribe un comando para NEO';
  String _lastSubmittedSpeech = '';

  @override
  void initState() {
    super.initState();
    _ownsApiClient = widget.apiClient == null;
    _ownsVoiceService = widget.voiceService == null;
    _apiClient = widget.apiClient ?? NeoApiClient();
    _voiceService = widget.voiceService ?? DeviceVoiceService();
    _sessionId = 'mobile-${DateTime.now().millisecondsSinceEpoch}';

    _initVoice();
    _checkBackendHealth();
  }

  Future<void> _initVoice() async {
    try {
      final enabled = await _voiceService.initialize(
        onListeningChanged: (bool listening) {
          if (!mounted) return;
          String? pendingCommand;
          setState(() {
            _isListening = listening;
            if (!listening &&
                _wordsSpoken.isNotEmpty &&
                _wordsSpoken != _lastSubmittedSpeech &&
                !_isSending) {
              pendingCommand = _wordsSpoken;
              _lastSubmittedSpeech = _wordsSpoken;
            }
          });
          final commandToSend = pendingCommand;
          if (commandToSend != null) {
            _submitCommand(commandToSend);
          }
        },
        onError: (String errorMsg) {
          if (!mounted) return;
          setState(() {
            _isListening = false;
            _statusMessage = 'No se pudo escuchar ($errorMsg)';
          });
        },
      );

      if (!mounted) return;
      setState(() {
        _speechEnabled = enabled;
        if (!enabled) {
          _statusMessage = 'Voz no disponible. Usa el campo de texto.';
        }
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _speechEnabled = false;
        _statusMessage = 'Permiso de micrófono requerido para comandos por voz.';
      });
    }
  }

  Future<void> _checkBackendHealth() async {
    try {
      final health = await _apiClient.checkHealth();
      if (!mounted) return;
      setState(() {
        _backendHealthy = health.isOk;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _backendHealthy = false;
      });
    }
  }

  Future<void> _submitCommand(String rawText) async {
    final question = rawText.trim();
    if (_isSending || question.isEmpty) return;

    setState(() {
      _isSending = true;
      _wordsSpoken = '';
      _statusMessage = 'Procesando: "$question"';
      _entries.add(ConversationEntry(isUser: true, text: question));
    });
    _scrollToBottom();

    try {
      final result = await _apiClient.sendMessage(
        question,
        sessionId: _sessionId,
      );
      if (!mounted) return;

      final reply = result.response.isNotEmpty
          ? result.response
          : 'Comando ejecutado correctamente.';

      setState(() {
        _backendHealthy = true;
        _statusMessage = reply;
        _entries.add(
          ConversationEntry(
            isUser: false,
            text: reply,
            actions: result.actions,
          ),
        );
      });
      _scrollToBottom();

      await _voiceService.speak(reply);
    } on NeoApiException catch (exc) {
      if (!mounted) return;
      setState(() {
        _backendHealthy = false;
        _statusMessage = exc.message;
        _entries.add(
          ConversationEntry(
            isUser: false,
            text: exc.message,
            isError: true,
          ),
        );
      });
      _scrollToBottom();
    } finally {
      if (mounted) {
        setState(() {
          _isSending = false;
        });
      }
    }
  }

  Future<void> _toggleListening() async {
    if (_isSending) return;
    if (_isListening) {
      await _voiceService.stopListening();
      if (!mounted) return;
      final spoken = _wordsSpoken.trim();
      setState(() {
        _isListening = false;
      });
      if (spoken.isNotEmpty && spoken != _lastSubmittedSpeech) {
        _lastSubmittedSpeech = spoken;
        await _submitCommand(spoken);
      }
      return;
    }

    if (!_speechEnabled) {
      setState(() {
        _statusMessage = 'El micrófono no está disponible en este dispositivo.';
      });
      return;
    }

    _lastSubmittedSpeech = '';
    setState(() {
      _isListening = true;
      _wordsSpoken = '';
      _statusMessage = 'Escuchando...';
    });

    await _voiceService.startListening(
      onResult: (String words, bool isFinal) {
        if (!mounted) return;
        setState(() {
          _wordsSpoken = words;
        });
        if (isFinal && words.isNotEmpty && words != _lastSubmittedSpeech) {
          _lastSubmittedSpeech = words;
          _voiceService.stopListening();
          setState(() {
            _isListening = false;
          });
          _submitCommand(words);
        }
      },
    );
  }

  void _sendTypedCommand() {
    final text = _textController.text.trim();
    if (text.isEmpty || _isSending) return;
    _textController.clear();
    _submitCommand(text);
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        _scrollController.animateTo(
          _scrollController.position.maxScrollExtent,
          duration: const Duration(milliseconds: 250),
          curve: Curves.easeOut,
        );
      }
    });
  }

  @override
  void dispose() {
    _textController.dispose();
    _scrollController.dispose();
    if (_ownsVoiceService) {
      _voiceService.dispose();
    }
    if (_ownsApiClient) {
      _apiClient.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final activeText = _wordsSpoken.isNotEmpty ? _wordsSpoken : _statusMessage;

    return Scaffold(
      body: Container(
        decoration: const BoxDecoration(
          gradient: LinearGradient(
            colors: <Color>[
              Color(0xFF281259),
              Color(0xFF451FA5),
              Color(0xFF603EC7),
            ],
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
          ),
        ),
        child: SafeArea(
          child: Column(
            children: <Widget>[
              _buildHeader(),
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 20),
                child: Semantics(
                  liveRegion: true,
                  child: Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: const Color.fromRGBO(0, 0, 0, 0.25),
                      borderRadius: BorderRadius.circular(16),
                      border: Border.all(
                        color: const Color.fromRGBO(255, 255, 255, 0.18),
                      ),
                    ),
                    child: Text(
                      activeText,
                      textAlign: TextAlign.center,
                      style: const TextStyle(
                        fontSize: 15,
                        color: Colors.white,
                        fontWeight: FontWeight.w500,
                      ),
                    ),
                  ),
                ),
              ),
              const SizedBox(height: 12),
              Expanded(child: _buildConversationList()),
              _buildMicrophoneControl(),
              _buildTextInputBar(),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildHeader() {
    final String statusLabel;
    final Color badgeColor;
    if (_backendHealthy == null) {
      statusLabel = 'Verificando...';
      badgeColor = Colors.amber;
    } else if (_backendHealthy == true) {
      statusLabel = 'Conectado';
      badgeColor = Colors.greenAccent;
    } else {
      statusLabel = 'Sin conexión';
      badgeColor = Colors.redAccent;
    }

    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 12),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: <Widget>[
          const Text(
            'Asistente NEO',
            style: TextStyle(
              fontSize: 28,
              fontWeight: FontWeight.bold,
              color: Colors.white,
            ),
          ),
          Semantics(
            button: true,
            label: 'Estado del servidor: $statusLabel. Toca para reintentar.',
            child: InkWell(
              onTap: _checkBackendHealth,
              borderRadius: BorderRadius.circular(20),
              child: Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                decoration: BoxDecoration(
                  color: const Color.fromRGBO(255, 255, 255, 0.14),
                  borderRadius: BorderRadius.circular(20),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: <Widget>[
                    Icon(Icons.circle, size: 10, color: badgeColor),
                    const SizedBox(width: 6),
                    Text(
                      statusLabel,
                      style: const TextStyle(
                        fontSize: 12,
                        color: Colors.white,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildConversationList() {
    if (_entries.isEmpty) {
      return const Center(
        child: Padding(
          padding: EdgeInsets.symmetric(horizontal: 32),
          child: Text(
            'Prueba decir: "Prendé la luz de la cocina" o "Abrí la puerta".',
            textAlign: TextAlign.center,
            style: TextStyle(
              color: Color.fromRGBO(255, 255, 255, 0.78),
              fontSize: 15,
            ),
          ),
        ),
      );
    }

    return ListView.builder(
      controller: _scrollController,
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
      itemCount: _entries.length,
      itemBuilder: (BuildContext context, int index) {
        final entry = _entries[index];
        final alignment =
            entry.isUser ? Alignment.centerRight : Alignment.centerLeft;
        final bubbleColor = entry.isError
            ? const Color.fromRGBO(183, 28, 28, 0.85)
            : entry.isUser
                ? const Color.fromRGBO(255, 255, 255, 0.92)
                : const Color.fromRGBO(30, 15, 70, 0.78);
        final textColor =
            entry.isUser ? const Color(0xFF281259) : Colors.white;

        return Align(
          alignment: alignment,
          child: Container(
            margin: const EdgeInsets.symmetric(vertical: 5),
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
            constraints: const BoxConstraints(maxWidth: 320),
            decoration: BoxDecoration(
              color: bubbleColor,
              borderRadius: BorderRadius.circular(16),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(
                  entry.text,
                  style: TextStyle(color: textColor, fontSize: 15),
                ),
                if (entry.actions.isNotEmpty) ...<Widget>[
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 6,
                    runSpacing: 4,
                    children: entry.actions
                        .map(
                          (String action) => Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 8,
                              vertical: 3,
                            ),
                            decoration: BoxDecoration(
                              color:
                                  const Color.fromRGBO(255, 255, 255, 0.16),
                              borderRadius: BorderRadius.circular(8),
                            ),
                            child: Text(
                              action,
                              style: const TextStyle(
                                color: Colors.white,
                                fontSize: 11,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ),
                        )
                        .toList(),
                  ),
                ],
              ],
            ),
          ),
        );
      },
    );
  }

  Widget _buildMicrophoneControl() {
    final String micLabel = _isListening
        ? 'Detener escucha'
        : _isSending
            ? 'Procesando comando'
            : 'Hablar con NEO';

    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 12),
      child: Semantics(
        button: true,
        label: micLabel,
        child: Material(
          color: _isListening
              ? const Color(0xFFFF5252)
              : const Color.fromRGBO(255, 255, 255, 0.94),
          shape: const CircleBorder(),
          elevation: 6,
          child: InkWell(
            customBorder: const CircleBorder(),
            onTap: _isSending ? null : _toggleListening,
            child: SizedBox(
              width: 112,
              height: 112,
              child: Center(
                child: _isSending
                    ? const CircularProgressIndicator()
                    : Icon(
                        _isListening ? Icons.mic : Icons.mic_off,
                        color: _isListening
                            ? Colors.white
                            : const Color(0xFF423087),
                        size: 52,
                      ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildTextInputBar() {
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
      child: Row(
        children: <Widget>[
          Expanded(
            child: TextField(
              controller: _textController,
              enabled: !_isSending,
              textInputAction: TextInputAction.send,
              onSubmitted: (_) => _sendTypedCommand(),
              style: const TextStyle(color: Colors.white),
              decoration: InputDecoration(
                hintText: 'Escribe un comando para NEO...',
                hintStyle: const TextStyle(
                  color: Color.fromRGBO(255, 255, 255, 0.65),
                ),
                filled: true,
                fillColor: const Color.fromRGBO(0, 0, 0, 0.28),
                contentPadding: const EdgeInsets.symmetric(
                  horizontal: 16,
                  vertical: 12,
                ),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(24),
                  borderSide: BorderSide.none,
                ),
              ),
            ),
          ),
          const SizedBox(width: 8),
          Semantics(
            button: true,
            label: 'Enviar comando escrito',
            child: IconButton.filled(
              onPressed: _isSending ? null : _sendTypedCommand,
              icon: const Icon(Icons.send),
              style: IconButton.styleFrom(
                backgroundColor: Colors.white,
                foregroundColor: const Color(0xFF423087),
                minimumSize: const Size(48, 48),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
