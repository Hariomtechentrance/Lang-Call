import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:web_socket_channel/web_socket_channel.dart';

class WebSocketManager {
  final void Function(Uint8List bytes) onAudioReceived;
  final void Function(String original, String translated) onTranscriptReceived;
  final void Function(String slot) onConnected;
  final void Function() onBothConnected;
  final void Function(int attempt) onReconnecting;
  final void Function() onReconnected;
  final void Function() onCallTimeout;
  final void Function(String msg) onError;

  WebSocketManager({
    required this.onAudioReceived,
    required this.onTranscriptReceived,
    required this.onConnected,
    required this.onBothConnected,
    required this.onReconnecting,
    required this.onReconnected,
    required this.onCallTimeout,
    required this.onError,
  });

  WebSocketChannel? _channel;
  StreamSubscription? _sub;
  bool _destroyed = false;
  int _reconnectAttempts = 0;
  static const _maxReconnectAttempts = 4;
  Timer? _reconnectTimer;

  // Saved for reconnect
  String _wsBase = '', _roomId = '', _language = '', _token = '';

  void connect(String wsBase, String roomId, String language, String token) {
    _wsBase = wsBase;
    _roomId = roomId;
    _language = language;
    _token = token;
    _destroyed = false;
    _openSocket();
  }

  void _openSocket() {
    final uri = Uri.parse('$_wsBase/ws/$_roomId?token=$_token');
    _channel = WebSocketChannel.connect(uri);

    // Send language init once connected
    _channel!.sink.add(jsonEncode({'language': _language}));

    _sub = _channel!.stream.listen(
      _onMessage,
      onDone: _onDone,
      onError: (e) => _onFail(e.toString()),
      cancelOnError: false,
    );
    _reconnectAttempts = 0;
  }

  void _onMessage(dynamic raw) {
    if (raw is String) {
      try {
        final json = jsonDecode(raw) as Map<String, dynamic>;
        switch (json['type']) {
          case 'joined':
            onConnected(json['slot'] ?? '');
          case 'peer_joined':
            onBothConnected();
          case 'call_timeout':
            onCallTimeout();
          case 'audio':
            final original = json['original'] as String? ?? '';
            final translated = json['translated'] as String? ?? '';
            if (original.isNotEmpty) onTranscriptReceived(original, translated);
            final b64 = json['audio_b64'] as String? ?? '';
            if (b64.isNotEmpty) {
              onAudioReceived(base64Decode(b64));
            }
          case 'error':
            onError(json['msg'] ?? 'Unknown error');
        }
      } catch (_) {}
    }
  }

  void _onDone() {
    if (!_destroyed) _scheduleReconnect('Connection closed');
  }

  void _onFail(String reason) {
    if (!_destroyed) _scheduleReconnect(reason);
  }

  void _scheduleReconnect(String reason) {
    if (_destroyed || _reconnectAttempts >= _maxReconnectAttempts) {
      onError('$reason (gave up after $_maxReconnectAttempts attempts)');
      return;
    }
    _reconnectAttempts++;
    onReconnecting(_reconnectAttempts);

    // Exponential backoff: 2s, 4s, 8s, 16s
    final delay = Duration(seconds: 1 << _reconnectAttempts);
    _reconnectTimer = Timer(delay, () {
      if (!_destroyed) {
        _sub?.cancel();
        _channel = null;
        _openSocket();
        if (_reconnectAttempts > 1) onReconnected();
      }
    });
  }

  void sendAudio(Uint8List bytes) {
    try { _channel?.sink.add(bytes); } catch (_) {}
  }

  void disconnect() {
    _destroyed = true;
    _reconnectTimer?.cancel();
    _sub?.cancel();
    _channel?.sink.close(1000, 'User left');
    _channel = null;
  }
}
