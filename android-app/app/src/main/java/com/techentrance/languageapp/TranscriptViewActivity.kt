package com.techentrance.languageapp

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.text.format.DateFormat
import android.view.Gravity
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.techentrance.languageapp.databinding.ActivityTranscriptViewBinding
import com.techentrance.languageapp.db.AppDatabase
import com.techentrance.languageapp.db.TranscriptEntity
import kotlinx.coroutines.launch
import java.util.Date

class TranscriptViewActivity : AppCompatActivity() {

    companion object {
        const val EXTRA_ROOM_ID = "room_id"
        const val EXTRA_CALLEE_NAME = "callee_name"
        const val EXTRA_DATE = "call_date"
    }

    private lateinit var binding: ActivityTranscriptViewBinding
    private var entries: List<TranscriptEntity> = emptyList()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityTranscriptViewBinding.inflate(layoutInflater)
        setContentView(binding.root)
        supportActionBar?.hide()

        val roomId = intent.getStringExtra(EXTRA_ROOM_ID) ?: return
        val calleeName = intent.getStringExtra(EXTRA_CALLEE_NAME) ?: "Unknown"
        val callDate = intent.getStringExtra(EXTRA_DATE) ?: ""

        binding.tvTitle.text = "Transcript · $calleeName"
        binding.tvInfo.text = if (callDate.isNotEmpty()) "Call on $callDate" else roomId

        binding.btnBack.setOnClickListener { finish() }
        binding.btnCopy.setOnClickListener { copyAll() }
        binding.btnShare.setOnClickListener { shareAll() }

        binding.rvTranscript.layoutManager = LinearLayoutManager(this)
        loadTranscript(roomId)
    }

    private fun loadTranscript(roomId: String) {
        binding.progressTranscript.visibility = View.VISIBLE
        lifecycleScope.launch {
            entries = AppDatabase.get(this@TranscriptViewActivity).transcriptDao().getByRoom(roomId)
            binding.progressTranscript.visibility = View.GONE
            if (entries.isEmpty()) {
                binding.layoutEmpty.visibility = View.VISIBLE
            } else {
                binding.rvTranscript.adapter = TranscriptAdapter(entries)
            }
        }
    }

    private fun buildText(): String = buildString {
        entries.forEach { e ->
            val speaker = if (e.speakerSlot == "me") "Me" else "Them"
            val time = DateFormat.format("hh:mm a", Date(e.timestampMs))
            appendLine("[$time] $speaker:")
            appendLine(e.originalText)
            if (e.translatedText.isNotEmpty()) appendLine("→ ${e.translatedText}")
            appendLine()
        }
    }

    private fun copyAll() {
        if (entries.isEmpty()) { Toast.makeText(this, "No transcript to copy", Toast.LENGTH_SHORT).show(); return }
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("LangCall Transcript", buildText()))
        Toast.makeText(this, "Transcript copied to clipboard ✓", Toast.LENGTH_SHORT).show()
    }

    private fun shareAll() {
        if (entries.isEmpty()) { Toast.makeText(this, "No transcript to share", Toast.LENGTH_SHORT).show(); return }
        startActivity(Intent.createChooser(
            Intent(Intent.ACTION_SEND).apply {
                type = "text/plain"
                putExtra(Intent.EXTRA_TEXT, buildText())
                putExtra(Intent.EXTRA_SUBJECT, "LangCall Transcript — ${binding.tvTitle.text}")
            }, "Share transcript via"
        ))
    }

    private inner class TranscriptAdapter(private val items: List<TranscriptEntity>) :
        RecyclerView.Adapter<TranscriptAdapter.VH>() {

        inner class VH(v: View) : RecyclerView.ViewHolder(v) {
            val tvSpeaker: TextView = v.findViewById(R.id.tvSpeaker)
            val bubbleLayout: LinearLayout = v.findViewById(R.id.bubbleLayout)
            val tvOriginal: TextView = v.findViewById(R.id.tvOriginal)
            val tvTranslated: TextView = v.findViewById(R.id.tvTranslated)
            val tvTime: TextView = v.findViewById(R.id.tvTime)
        }

        override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
            val v = LayoutInflater.from(parent.context).inflate(R.layout.item_transcript, parent, false)
            return VH(v)
        }

        override fun getItemCount() = items.size

        override fun onBindViewHolder(holder: VH, position: Int) {
            val entry = items[position]
            val isMe = entry.speakerSlot == "me"

            holder.tvSpeaker.text = if (isMe) "You" else entry.otherPersonName
            holder.tvSpeaker.setTextColor(if (isMe) Color.parseColor("#FF6200EE") else Color.parseColor("#FF16213E"))

            holder.tvOriginal.text = entry.originalText
            holder.tvTranslated.text = entry.translatedText.ifEmpty { "—" }
            holder.tvTime.text = DateFormat.format("hh:mm a", Date(entry.timestampMs))

            // Align bubble: mine on right, theirs on left
            val params = holder.itemView.layoutParams as? RecyclerView.LayoutParams
                ?: RecyclerView.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            holder.itemView.layoutParams = params

            (holder.bubbleLayout.layoutParams as LinearLayout.LayoutParams).apply {
                gravity = if (isMe) Gravity.END else Gravity.START
            }
            (holder.tvSpeaker.layoutParams as LinearLayout.LayoutParams).gravity =
                if (isMe) Gravity.END else Gravity.START
            (holder.tvTime.layoutParams as LinearLayout.LayoutParams).gravity =
                if (isMe) Gravity.END else Gravity.START

            holder.bubbleLayout.setBackgroundResource(
                if (isMe) R.drawable.bubble_me else R.drawable.bubble_them
            )
        }
    }
}
