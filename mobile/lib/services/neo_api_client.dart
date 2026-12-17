import 'dart:async';
import 'dart:convert';

import 'package:neo_assistant/config/app_config.dart';
import 'package:neo_assistant/models/assistant_models.dart';
import 'package:http/http.dart' as http;

class NeoApiException implements Exception {
  const NeoApiException(this.message, {this.statusCode});

  final String message;
  final int? statusCode;

  @override
  String toString() => message;
}

class NeoApiClient {
  NeoApiClient({
    String? baseUrl,
    String? apiKey,
    http.Client? httpClient,
    Duration timeout = const Duration(seconds: 15),
  })  : baseUrl = _normalizeBaseUrl(baseUrl ?? AppConfig.apiBaseUrl),
        apiKey = (apiKey ?? AppConfig.apiKey).trim(),
        _client = httpClient ?? http.Client(),
        _ownsClient = httpClient == null,
        _timeout = timeout;

  final String baseUrl;
  final String apiKey;
  final http.Client _client;
  final bool _ownsClient;
  final Duration _timeout;

  static String _normalizeBaseUrl(String raw) {
    var trimmed = raw.trim();
    while (trimmed.endsWith('/')) {
      trimmed = trimmed.substring(0, trimmed.length - 1);
    }
    return trimmed;
  }

  Map<String, String> _buildHeaders({bool jsonContent = false}) {
    final headers = <String, String>{};
    if (jsonContent) {
      headers['Content-Type'] = 'application/json';
    }
    if (apiKey.isNotEmpty) {
      headers['X-API-Key'] = apiKey;
    }
    return headers;
  }

  Future<HealthStatus> checkHealth() async {
    final uri = Uri.parse('$baseUrl/health');
    try {
      final response = await _client
          .get(uri, headers: _buildHeaders())
          .timeout(const Duration(seconds: 5));

      if (response.statusCode != 200) {
        throw NeoApiException(
          _extractErrorMessage(response),
          statusCode: response.statusCode,
        );
      }

      final decoded = jsonDecode(response.body);
      if (decoded is! Map<String, dynamic>) {
        throw const NeoApiException('Respuesta inválida del servidor.');
      }
      return HealthStatus.fromJson(decoded);
    } on TimeoutException {
      throw NeoApiException('Tiempo de espera agotado al conectar con $baseUrl.');
    } on NeoApiException {
      rethrow;
    } catch (_) {
      throw NeoApiException('No se pudo conectar con $baseUrl.');
    }
  }

  Future<AssistantResponse> sendMessage(
    String text, {
    String? sessionId,
  }) async {
    final uri = Uri.parse('$baseUrl/api');
    final payload = <String, dynamic>{'text': text};
    if (sessionId != null && sessionId.trim().isNotEmpty) {
      payload['session_id'] = sessionId.trim();
    }

    try {
      final response = await _client
          .post(
            uri,
            headers: _buildHeaders(jsonContent: true),
            body: jsonEncode(payload),
          )
          .timeout(_timeout);

      if (response.statusCode != 200) {
        throw NeoApiException(
          _extractErrorMessage(response),
          statusCode: response.statusCode,
        );
      }

      final decoded = jsonDecode(response.body);
      if (decoded is! Map<String, dynamic>) {
        throw const NeoApiException('Respuesta JSON inválida del servidor.');
      }
      return AssistantResponse.fromJson(decoded);
    } on TimeoutException {
      throw const NeoApiException(
        'El asistente tardó demasiado en responder. Inténtalo nuevamente.',
      );
    } on FormatException {
      throw const NeoApiException('El servidor devolvió una respuesta ilegible.');
    } on NeoApiException {
      rethrow;
    } catch (_) {
      throw NeoApiException('No se pudo conectar con $baseUrl.');
    }
  }

  String _extractErrorMessage(http.Response response) {
    try {
      final decoded = jsonDecode(response.body);
      if (decoded is Map<String, dynamic> && decoded['error'] != null) {
        return decoded['error'].toString();
      }
    } catch (_) {
      // Ignorar si el cuerpo no es JSON
    }
    return 'Error del servidor (${response.statusCode})';
  }

  void dispose() {
    if (_ownsClient) {
      _client.close();
    }
  }
}
