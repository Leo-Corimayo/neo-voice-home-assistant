/// Data models for NEO backend API payloads and UI conversation state.
class AssistantResponse {
  const AssistantResponse({
    required this.response,
    required this.actions,
    this.devices = const <String, dynamic>{},
  });

  factory AssistantResponse.fromJson(Map<String, dynamic> json) {
    final rawActions = json['actions'];
    final actions = rawActions is List
        ? rawActions.map((dynamic e) => e.toString()).toList()
        : const <String>[];
    final rawDevices = json['devices'];
    final devices = rawDevices is Map<String, dynamic>
        ? Map<String, dynamic>.from(rawDevices)
        : const <String, dynamic>{};

    return AssistantResponse(
      response: (json['response'] ?? '').toString(),
      actions: actions,
      devices: devices,
    );
  }

  final String response;
  final List<String> actions;
  final Map<String, dynamic> devices;
}

class HealthStatus {
  const HealthStatus({
    required this.status,
    required this.model,
    required this.hardwareMode,
  });

  factory HealthStatus.fromJson(Map<String, dynamic> json) {
    return HealthStatus(
      status: (json['status'] ?? 'unknown').toString(),
      model: (json['model'] ?? '').toString(),
      hardwareMode: (json['hardware_mode'] ?? '').toString(),
    );
  }

  final String status;
  final String model;
  final String hardwareMode;

  bool get isOk => status.toLowerCase() == 'ok';
}

class ConversationEntry {
  const ConversationEntry({
    required this.isUser,
    required this.text,
    this.actions = const <String>[],
    this.isError = false,
  });

  final bool isUser;
  final String text;
  final List<String> actions;
  final bool isError;
}
