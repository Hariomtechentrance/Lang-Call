package com.techentrance.languageapp.data

import android.content.Context
import android.view.View
import android.view.ViewGroup
import android.widget.ArrayAdapter

/**
 * Adapter for every language picker. Items are in INDIAN_LANGUAGES order, so a spinner
 * position maps straight to a language code. Coming-soon languages are listed (so people see
 * they're planned) but greyed out and can't be picked.
 */
fun languageAdapter(context: Context): ArrayAdapter<String> {
    val labels = INDIAN_LANGUAGES.map { code ->
        val label = LANGUAGE_LABELS[code] ?: code
        if (code in COMING_SOON_LANGUAGES) "$label (coming soon)" else label
    }
    return object : ArrayAdapter<String>(context, android.R.layout.simple_spinner_dropdown_item, labels) {
        override fun areAllItemsEnabled() = false

        override fun isEnabled(position: Int) = INDIAN_LANGUAGES[position] !in COMING_SOON_LANGUAGES

        override fun getDropDownView(position: Int, convertView: View?, parent: ViewGroup): View =
            super.getDropDownView(position, convertView, parent).apply {
                alpha = if (isEnabled(position)) 1f else 0.4f
            }
    }
}
