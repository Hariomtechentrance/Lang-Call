package com.techentrance.languageapp

import android.media.AudioAttributes
import android.media.MediaPlayer
import android.util.Log
import java.io.File

/**
 * Plays translated sentences one after another, in the order they arrive: a new sentence
 * waits for the one playing instead of cutting it off.
 *
 * Plays as call audio (earpiece, or the loudspeaker when Speaker is on), like a phone call.
 * Use from the main thread only.
 */
class AudioPlayer(
    private val cacheDir: File,
    /** true when the first queued sentence starts, false when the last one has finished */
    private val onPlayingChanged: (Boolean) -> Unit = {},
) {
    private val TAG = "AudioPlayer"
    private val queue = ArrayDeque<File>()
    private var mediaPlayer: MediaPlayer? = null

    val isPlaying: Boolean get() = mediaPlayer != null

    fun enqueueMp3(audioBytes: ByteArray) {
        try {
            // MediaPlayer needs a file path
            val file = File(cacheDir, "translated_audio_${System.nanoTime()}.mp3")
            file.writeBytes(audioBytes)
            queue.addLast(file)
        } catch (e: Exception) {
            Log.e(TAG, "Couldn't store audio: ${e.message}")
            return
        }
        if (mediaPlayer == null) {
            onPlayingChanged(true)
            playNext()
        }
    }

    private fun playNext() {
        val file = queue.removeFirstOrNull()
        if (file == null) {
            onPlayingChanged(false)
            return
        }
        val player = MediaPlayer()
        try {
            player.setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build()
            )
            player.setDataSource(file.absolutePath)
            player.setOnCompletionListener { finished(it, file) }
            player.setOnErrorListener { p, what, extra ->
                Log.e(TAG, "Playback error $what/$extra")
                finished(p, file)
                true
            }
            player.prepare()
            mediaPlayer = player
            player.start()
        } catch (e: Exception) {
            Log.e(TAG, "Playback error: ${e.message}")
            player.release()
            file.delete()
            mediaPlayer = null
            playNext()
        }
    }

    private fun finished(player: MediaPlayer, file: File) {
        if (mediaPlayer !== player) return   // already released
        player.release()
        file.delete()
        mediaPlayer = null
        playNext()
    }

    fun release() {
        mediaPlayer?.release()
        mediaPlayer = null
        queue.forEach { it.delete() }
        queue.clear()
    }
}
