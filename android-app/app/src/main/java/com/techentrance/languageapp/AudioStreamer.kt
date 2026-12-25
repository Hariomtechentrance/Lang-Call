package com.techentrance.languageapp

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.AudioEffect
import android.media.audiofx.NoiseSuppressor
import android.util.Log
import kotlinx.coroutines.*

/**
 * Streams the microphone to the server as raw 16 kHz mono PCM16, in small pieces.
 * The server cuts the stream into whole sentences itself, so small pieces let it notice
 * the end of a sentence sooner.
 */
class AudioStreamer(
    private val onChunkReady: (ByteArray) -> Unit
) {
    private val TAG = "AudioStreamer"

    private val SAMPLE_RATE = 16000
    private val CHANNEL_CONFIG = AudioFormat.CHANNEL_IN_MONO
    private val AUDIO_FORMAT = AudioFormat.ENCODING_PCM_16BIT
    private val CHUNK_DURATION_MS = 100
    private val chunkBytes = SAMPLE_RATE * CHUNK_DURATION_MS / 1000 * 2   // 2 bytes per sample = 3200

    private var audioRecord: AudioRecord? = null
    private val effects = mutableListOf<AudioEffect>()
    private var streamingJob: Job? = null
    private val scope = CoroutineScope(Dispatchers.IO + SupervisorJob())

    @SuppressLint("MissingPermission")   // CallActivity asks for RECORD_AUDIO before starting
    fun startStreaming() {
        if (audioRecord != null) return
        val minBuffer = AudioRecord.getMinBufferSize(SAMPLE_RATE, CHANNEL_CONFIG, AUDIO_FORMAT)
        val bufferSize = maxOf(minBuffer, chunkBytes * 4)
        // VOICE_COMMUNICATION is the source phone-call apps use: the phone's echo canceller and
        // noise suppression are on, so the translated voice playing from the speaker is not
        // picked up and sent back as if the user had said it. Plain MIC is the fallback.
        val record = listOf(MediaRecorder.AudioSource.VOICE_COMMUNICATION, MediaRecorder.AudioSource.MIC)
            .firstNotNullOfOrNull { source ->
                try {
                    val r = AudioRecord(source, SAMPLE_RATE, CHANNEL_CONFIG, AUDIO_FORMAT, bufferSize)
                    if (r.state == AudioRecord.STATE_INITIALIZED) r else { r.release(); null }
                } catch (e: Exception) {
                    Log.w(TAG, "Audio source $source unavailable: ${e.message}")
                    null
                }
            } ?: run { Log.e(TAG, "No microphone available"); return }

        if (AcousticEchoCanceler.isAvailable()) {
            AcousticEchoCanceler.create(record.audioSessionId)?.let { it.enabled = true; effects += it }
        }
        if (NoiseSuppressor.isAvailable()) {
            NoiseSuppressor.create(record.audioSessionId)?.let { it.enabled = true; effects += it }
        }

        audioRecord = record
        record.startRecording()
        Log.d(TAG, "Recording started (echo canceller: ${effects.any { it is AcousticEchoCanceler }})")

        streamingJob = scope.launch {
            val buffer = ByteArray(chunkBytes)
            while (isActive) {
                val bytesRead = record.read(buffer, 0, buffer.size)
                if (bytesRead > 0) onChunkReady(buffer.copyOf(bytesRead))
                else if (bytesRead < 0) break   // recorder was released
            }
        }
    }

    fun stopStreaming() {
        streamingJob?.cancel()
        streamingJob = null
        effects.forEach { runCatching { it.release() } }
        effects.clear()
        audioRecord?.let {
            runCatching { it.stop() }
            it.release()
        }
        audioRecord = null
        Log.d(TAG, "Recording stopped")
    }
}
