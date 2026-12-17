import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:neo_assistant/pages/home_page.dart';
import 'package:neo_assistant/services/neo_api_client.dart';
import 'package:neo_assistant/services/voice_service.dart';

class FakeVoiceService implements VoiceService {
  FakeVoiceService({this.available = true});

  final bool available;
  final List<String> spokenTexts = <String>[];
  bool isListening = false;
  void Function(String words, bool isFinal)? _onResult;
  ValueChanged<bool>? _onListeningChanged;

  @override
  Future<bool> initialize({
    required ValueChanged<bool> onListeningChanged,
    required ValueChanged<String> onError,
  }) async {
    _onListeningChanged = onListeningChanged;
    return available;
  }

  @override
  Future<void> startListening({
    required void Function(String words, bool isFinal) onResult,
  }) async {
    isListening = true;
    _onResult = onResult;
    _onListeningChanged?.call(true);
  }

  void simulateSpeech(String words, {bool isFinal = true}) {
    _onResult?.call(words, isFinal);
  }

  @override
  Future<void> stopListening() async {
    isListening = false;
    _onListeningChanged?.call(false);
  }

  @override
  Future<void> speak(String text) async {
    spokenTexts.add(text);
  }

  @override
  Future<void> stopSpeaking() async {}

  @override
  void dispose() {}
}

NeoApiClient _buildMockApiClient({
  int apiStatusCode = 200,
  Map<String, dynamic>? apiBody,
}) {
  final mockHttp = MockClient((http.Request request) async {
    if (request.url.path == '/health') {
      return http.Response(
        jsonEncode(<String, dynamic>{
          'status': 'ok',
          'model': 'gpt-5-mini',
          'hardware_mode': 'mock',
        }),
        200,
      );
    }
    if (request.url.path == '/api') {
      return http.Response(
        jsonEncode(
          apiBody ??
              <String, dynamic>{
                'response': 'Encendí la luz de la cocina.',
                'actions': <String>['encender_cocina'],
              },
        ),
        apiStatusCode,
      );
    }
    return http.Response('Not found', 404);
  });

  return NeoApiClient(
    baseUrl: 'http://localhost:5000',
    httpClient: mockHttp,
  );
}

void main() {
  testWidgets('Asistente NEO renders title, mic button, and text input',
      (WidgetTester tester) async {
    final fakeVoice = FakeVoiceService();
    final apiClient = _buildMockApiClient();

    await tester.pumpWidget(
      MaterialApp(
        home: HomePage(
          apiClient: apiClient,
          voiceService: fakeVoice,
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Asistente NEO'), findsOneWidget);
    expect(find.byIcon(Icons.mic_off), findsOneWidget);
    expect(find.byType(TextField), findsOneWidget);
    expect(find.text('Conectado'), findsOneWidget);
  });

  testWidgets('Submitting typed command shows reply, action chip, and speaks TTS',
      (WidgetTester tester) async {
    final fakeVoice = FakeVoiceService();
    final apiClient = _buildMockApiClient();

    await tester.pumpWidget(
      MaterialApp(
        home: HomePage(
          apiClient: apiClient,
          voiceService: fakeVoice,
        ),
      ),
    );
    await tester.pumpAndSettle();

    await tester.enterText(find.byType(TextField), 'Prendé la cocina');
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();

    expect(find.text('Prendé la cocina'), findsOneWidget);
    expect(find.text('Encendí la luz de la cocina.'), findsWidgets);
    expect(find.text('encender_cocina'), findsOneWidget);
    expect(fakeVoice.spokenTexts, <String>['Encendí la luz de la cocina.']);
  });

  testWidgets('Backend error displays readable error message',
      (WidgetTester tester) async {
    final fakeVoice = FakeVoiceService();
    final apiClient = _buildMockApiClient(
      apiStatusCode: 503,
      apiBody: <String, dynamic>{'error': 'Arduino disconnected'},
    );

    await tester.pumpWidget(
      MaterialApp(
        home: HomePage(
          apiClient: apiClient,
          voiceService: fakeVoice,
        ),
      ),
    );
    await tester.pumpAndSettle();

    await tester.enterText(find.byType(TextField), 'Abrí la puerta');
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();

    expect(find.text('Arduino disconnected'), findsWidgets);
    expect(fakeVoice.spokenTexts, isEmpty);
  });

  testWidgets('Microphone tap starts listening and submits final voice result',
      (WidgetTester tester) async {
    final fakeVoice = FakeVoiceService();
    final apiClient = _buildMockApiClient(
      apiBody: <String, dynamic>{
        'response': 'La puerta fue abierta.',
        'actions': <String>['abrir_puerta'],
      },
    );

    await tester.pumpWidget(
      MaterialApp(
        home: HomePage(
          apiClient: apiClient,
          voiceService: fakeVoice,
        ),
      ),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.byIcon(Icons.mic_off));
    await tester.pump();
    expect(find.byIcon(Icons.mic), findsOneWidget);

    fakeVoice.simulateSpeech('Abrí la puerta', isFinal: true);
    await tester.pumpAndSettle();

    expect(find.text('Abrí la puerta'), findsOneWidget);
    expect(find.text('abrir_puerta'), findsOneWidget);
    expect(fakeVoice.spokenTexts, <String>['La puerta fue abierta.']);
  });
}
