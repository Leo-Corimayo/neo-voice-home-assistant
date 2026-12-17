import 'package:material_ui/material_ui.dart';
import 'package:neo_assistant/pages/home_page.dart';

void main() {
  runApp(const NeoAssistantApp());
}

class NeoAssistantApp extends StatelessWidget {
  const NeoAssistantApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'NEO Voice Assistant',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: Colors.deepPurple),
        useMaterial3: true,
      ),
      home: const HomePage(),
    );
  }
}
