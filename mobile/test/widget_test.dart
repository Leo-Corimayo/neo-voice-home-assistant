import 'package:asistente_virtual/main.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('Asistente NEO renders title and microphone button', (WidgetTester tester) async {
    await tester.pumpWidget(const MyApp());

    expect(find.text('Asistente NEO'), findsOneWidget);
    expect(find.byIcon(Icons.mic_off), findsOneWidget);
  });
}
