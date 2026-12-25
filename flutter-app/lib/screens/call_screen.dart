import 'dart:async';
import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:wakelock_plus/wakelock_plus.dart';
import '../constants.dart';
import '../db/transcript_db.dart';
import '../services/api_service.dart';
import '../services/audio_service.dart';
import '../services/session_manager.dart';
import '../services/websocket_manager.dart';
import '../theme/app_theme.dart';

class CallScreen extends StatefulWidget {
  final String roomId, myLanguage, calleeName, calleeLanguage;
  final int calleeId, callId;

  const CallScreen({
    super.key,
    required this.roomId,
    required this.myLanguage,
    required this.calleeName,
    required this.calleeId,
    required this.calleeLanguage,
    required this.callId,
  });

  @override
  State<CallScreen> createState() => _CallScreenState();
}

class _CallScreenState extends State<CallScreen> {
  final _session = SessionManager();
  late final ApiService _api = ApiService(_session);
  final _audio = AudioService();
  late final WebSocketManager _ws;

  bool _callActive = false;
  bool _muted = false;
  bool _speakerOn = false;
  String _statusText = 'Connecting…';
  String _original = '';
  String _translated = '';
  String _callStatus = 'timeout';

  // Timer
  int _elapsedSeconds = 0;
  Timer? _timer;

  // Speaking animation
  int _dotFrame = 0;
  Timer? _dotTimer;
  final _dotFrames = ['●○○', '●●○', '●●●', '○●●', '○○●'];
  bool _peerSpeaking = false;

  // 2-min call timeout if peer never joins
  Timer? _joinTimeout;

  StreamSubscription<Uint8List>? _micSub;

  @override
  void initState() {
    super.initState();
    WakelockPlus.enable();
    _setupWebSocket();
  }

  Future<void> _setupWebSocket() async {
    final serverUrl = await _session.serverUrl ?? kDefaultServerUrl;
    final wsBase = serverUrl.replaceFirst('https://', 'wss://').replaceFirst('http://', 'ws://');
    final token = await _session.token ?? '';

    _ws = WebSocketManager(
      onAudioReceived: (bytes) {
        _audio.playMp3(bytes);
        _showSpeakingAnim();
      },
      onTranscriptReceived: (orig, trans) {
        if (mounted) {
          setState(() { _original = orig; _translated = trans; });
          _saveTranscript(orig, trans, 'them');
        }
      },
      onConnected: (slot) {
        if (mounted) setState(() => _statusText = slot == 'user_a' ? 'Ringing… waiting for ${widget.calleeName}' : 'Connected — speak now');
        // 2-minute timeout waiting for peer
        _joinTimeout = Timer(const Duration(minutes: 2), _onCallTimeout);
        if (widget.callId != -1) {
          _api.answerCall(widget.callId).catchError((_) => null);
        }
      },
      onBothConnected: () {
        _joinTimeout?.cancel();
        if (mounted) {
          setState(() { _statusText = 'Call active 🟢'; _callActive = true; _callStatus = 'completed'; });
          _startTimer();
          _startStreaming();
        }
      },
      onReconnecting: (n) {
        if (mounted) setState(() => _statusText = 'Reconnecting… (attempt $n)');
      },
      onReconnected: () {
        if (mounted) setState(() => _statusText = 'Reconnected ✓');
      },
      onCallTimeout: _onCallTimeout,
      onError: (msg) {
        if (mounted) setState(() => _statusText = 'Error: $msg');
      },
    );

    _ws.connect(wsBase, widget.roomId, widget.myLanguage, token);
  }

  void _onCallTimeout() {
    if (mounted) setState(() => _statusText = 'Call timed out — no response');
    Future.delayed(const Duration(seconds: 2), _endCall);
  }

  Future<void> _startStreaming() async {
    if (!await _audio.hasPermission) return;
    try {
      final stream = await _audio.startStreaming();
      _micSub = stream.listen((chunk) {
        if (_callActive && !_muted) _ws.sendAudio(chunk);
      });
    } catch (_) {}
  }

  void _startTimer() {
    _timer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted) setState(() => _elapsedSeconds++);
    });
  }

  void _showSpeakingAnim() {
    setState(() => _peerSpeaking = true);
    _dotTimer?.cancel();
    _dotTimer = Timer.periodic(const Duration(milliseconds: 200), (_) {
      if (mounted) setState(() => _dotFrame = (_dotFrame + 1) % _dotFrames.length);
    });
    Future.delayed(const Duration(seconds: 2), () {
      _dotTimer?.cancel();
      if (mounted) setState(() => _peerSpeaking = false);
    });
  }

  void _toggleMute() => setState(() => _muted = !_muted);

  void _toggleSpeaker() => setState(() => _speakerOn = !_speakerOn);
  // Note: actual speaker routing on device needs platform channel; UI toggle is wired up here

  Future<void> _endCall() async {
    _micSub?.cancel();
    _timer?.cancel();
    _dotTimer?.cancel();
    _joinTimeout?.cancel();
    await _audio.stopStreaming();
    _ws.disconnect();
    WakelockPlus.disable();

    // Save call record
    await _api.saveCallRecord(
      roomId: widget.roomId, calleeId: widget.calleeId,
      calleeName: widget.calleeName, calleeLanguage: widget.calleeLanguage,
      callerLanguage: widget.myLanguage, durationSeconds: _elapsedSeconds,
      status: _callStatus,
    );

    if (mounted) Navigator.of(context).pop();
  }

  String _formatTime(int s) => '${(s ~/ 60).toString().padLeft(2, '0')}:${(s % 60).toString().padLeft(2, '0')}';

  Future<void> _saveTranscript(String orig, String trans, String speaker) async {
    await TranscriptDb.insert(TranscriptEntry(
      roomId: widget.roomId, otherPersonName: widget.calleeName,
      originalText: orig, translatedText: trans,
      speakerSlot: speaker, timestampMs: DateTime.now().millisecondsSinceEpoch,
    ));
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) { if (!didPop) _endCall(); },
      child: Scaffold(
        backgroundColor: kBg,
        body: SafeArea(
          child: Column(
            children: [
              // Status bar
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 16),
                color: _callActive ? kGreen.withAlpha(30) : kPrimary.withAlpha(30),
                child: Text(_statusText, textAlign: TextAlign.center,
                  style: TextStyle(color: _callActive ? kGreen : Colors.white70, fontWeight: FontWeight.w500)),
              ),

              Expanded(
                child: Padding(
                  padding: const EdgeInsets.all(20),
                  child: Column(
                    children: [
                      const SizedBox(height: 20),

                      // Avatar
                      Container(
                        width: 100, height: 100,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: kPrimary.withAlpha(40),
                          border: Border.all(color: _callActive ? kGreen : kPrimary, width: 3),
                        ),
                        child: Center(
                          child: Text(widget.calleeName.isNotEmpty ? widget.calleeName[0].toUpperCase() : '?',
                            style: const TextStyle(fontSize: 40, color: Colors.white, fontWeight: FontWeight.bold)),
                        ),
                      ),
                      const SizedBox(height: 16),
                      Text(widget.calleeName, style: const TextStyle(fontSize: 24, fontWeight: FontWeight.bold, color: Colors.white)),
                      const SizedBox(height: 4),
                      Text(
                        '${widget.myLanguage.capitalized} ↔ '
                        '${widget.calleeLanguage.isEmpty ? "?" : widget.calleeLanguage.capitalized}',
                        style: const TextStyle(color: Colors.white60),
                      ),
                      const SizedBox(height: 8),
                      if (_callActive)
                        Text(_formatTime(_elapsedSeconds),
                          style: const TextStyle(fontSize: 20, color: kGreen, fontWeight: FontWeight.bold)),

                      const SizedBox(height: 20),

                      // Speaking animation
                      if (_peerSpeaking)
                        Text(_dotFrames[_dotFrame],
                          style: const TextStyle(fontSize: 24, color: kPrimary, letterSpacing: 4)),

                      // Transcript
                      if (_original.isNotEmpty) ...[
                        const SizedBox(height: 16),
                        Container(
                          padding: const EdgeInsets.all(14),
                          decoration: BoxDecoration(color: kCard, borderRadius: BorderRadius.circular(12)),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text('They said:', style: TextStyle(color: Colors.white54, fontSize: 11)),
                              const SizedBox(height: 4),
                              Text(_original, style: const TextStyle(color: Colors.white70, fontSize: 13)),
                              const Divider(color: Colors.white12, height: 16),
                              Text('Translation:', style: TextStyle(color: Colors.white54, fontSize: 11)),
                              const SizedBox(height: 4),
                              Text(_translated.isEmpty ? '—' : _translated,
                                style: const TextStyle(color: Colors.white, fontSize: 14, fontWeight: FontWeight.w500)),
                            ],
                          ),
                        ),
                      ],

                      const Spacer(),

                      // Controls row
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                        children: [
                          _controlBtn(
                            icon: _muted ? Icons.mic_off : Icons.mic,
                            label: _muted ? 'Unmute' : 'Mute',
                            color: _muted ? kRed : Colors.white24,
                            onTap: _toggleMute,
                          ),
                          // End call button (larger)
                          GestureDetector(
                            onTap: _endCall,
                            child: Container(
                              width: 72, height: 72,
                              decoration: const BoxDecoration(shape: BoxShape.circle, color: kRed),
                              child: const Icon(Icons.call_end, color: Colors.white, size: 32),
                            ),
                          ),
                          _controlBtn(
                            icon: _speakerOn ? Icons.volume_up : Icons.volume_down,
                            label: _speakerOn ? 'Speaker' : 'Earpiece',
                            color: _speakerOn ? kPrimary : Colors.white24,
                            onTap: _toggleSpeaker,
                          ),
                        ],
                      ),
                      const SizedBox(height: 20),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _controlBtn({required IconData icon, required String label, required Color color, required VoidCallback onTap}) {
    return GestureDetector(
      onTap: onTap,
      child: Column(children: [
        Container(
          width: 56, height: 56,
          decoration: BoxDecoration(shape: BoxShape.circle, color: color),
          child: Icon(icon, color: Colors.white, size: 24),
        ),
        const SizedBox(height: 4),
        Text(label, style: const TextStyle(color: Colors.white54, fontSize: 11)),
      ]),
    );
  }

  @override
  void dispose() {
    _micSub?.cancel();
    _timer?.cancel();
    _dotTimer?.cancel();
    _joinTimeout?.cancel();
    _audio.dispose();
    _ws.disconnect();
    WakelockPlus.disable();
    super.dispose();
  }
}
