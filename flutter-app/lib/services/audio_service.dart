import 'dart:io';
import 'dart:typed_data';
import 'package:record/record.dart';
import 'package:audioplayers/audioplayers.dart';
import 'package:path_provider/path_provider.dart';

class AudioService {
  final AudioRecorder _recorder = AudioRecorder();
  final AudioPlayer _player = AudioPlayer();

  Stream<Uint8List>? _recordStream;
  bool _recording = false;

  // 16kHz mono PCM — matches Google STT config on backend
  static const _config = RecordConfig(
    encoder: AudioEncoder.pcm16bits,
    sampleRate: 16000,
    numChannels: 1,
  );

  Future<bool> get hasPermission => _recorder.hasPermission();

  Future<Stream<Uint8List>> startStreaming() async {
    if (_recording) await stopStreaming();
    _recordStream = await _recorder.startStream(_config);
    _recording = true;
    return _recordStream!;
  }

  Future<void> stopStreaming() async {
    _recording = false;
    await _recorder.stop();
    _recordStream = null;
  }

  Future<void> playMp3(Uint8List bytes) async {
    try {
      final tmpDir = await getTemporaryDirectory();
      final file = File('${tmpDir.path}/audio_${DateTime.now().millisecondsSinceEpoch}.mp3');
      await file.writeAsBytes(bytes);
      await _player.stop();
      await _player.play(DeviceFileSource(file.path));
      // Delete after playback completes
      _player.onPlayerComplete.first.then((_) => file.delete().catchError((_) => file));
    } catch (_) {}
  }

  Future<void> setSpeaker(bool on) async {
    // audioplayers uses device default; for speaker-phone we set audio mode
    // This is handled in call_screen via platform channel / audio session
  }

  Future<void> dispose() async {
    await stopStreaming();
    await _player.stop();
    await _player.dispose();
    await _recorder.dispose();
  }
}
