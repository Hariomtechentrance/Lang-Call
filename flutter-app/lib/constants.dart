import 'package:flutter/material.dart';

const String kDefaultServerUrl = 'https://lang-call.onrender.com';

const List<String> kIndianLanguages = [
  'hindi', 'kannada', 'tamil', 'telugu', 'bengali',
  'marathi', 'gujarati', 'malayalam', 'punjabi',
  'urdu', 'nepali',
  // coming soon (kept last so they sit together at the bottom of the picker)
  'odia', 'assamese', 'sindhi', 'maithili', 'konkani', 'sanskrit',
];

/// Not usable in calls yet: speech recognition can't understand them. Listed greyed out;
/// the server refuses them too. Same list as COMING_SOON in backend/languages.py.
const Set<String> kComingSoonLanguages = {
  'odia', 'assamese', 'maithili', 'konkani', 'sindhi', 'sanskrit',
};

/// Dropdown entries for a language picker: coming-soon languages shown but not selectable.
List<DropdownMenuItem<String>> languageMenuItems() => kIndianLanguages.map((l) {
      final soon = kComingSoonLanguages.contains(l);
      final label = kLanguageLabels[l] ?? l;
      return DropdownMenuItem(
        value: l,
        enabled: !soon,
        child: Text(soon ? '$label (coming soon)' : label,
            style: soon ? const TextStyle(color: Colors.white38) : null),
      );
    }).toList();

const Map<String, String> kLanguageLabels = {
  'hindi':     'Hindi — हिन्दी',
  'kannada':   'Kannada — ಕನ್ನಡ',
  'tamil':     'Tamil — தமிழ்',
  'telugu':    'Telugu — తెలుగు',
  'bengali':   'Bengali — বাংলা',
  'marathi':   'Marathi — मराठी',
  'gujarati':  'Gujarati — ગુજરાતી',
  'malayalam': 'Malayalam — മലയാളം',
  'punjabi':   'Punjabi — ਪੰਜਾਬੀ',
  'odia':      'Odia — ଓଡ଼ିଆ',
  'urdu':      'Urdu — اردو',
  'assamese':  'Assamese — অসমীয়া',
  'nepali':    'Nepali — नेपाली',
  'sindhi':    'Sindhi — سنڌي',
  'maithili':  'Maithili — मैथिली',
  'konkani':   'Konkani — कोंकणी',
  'sanskrit':  'Sanskrit — संस्कृतम्',
};

extension StringCapitalize on String {
  /// "hindi" → "Hindi". Empty strings stay empty.
  String get capitalized => isEmpty ? this : this[0].toUpperCase() + substring(1);
}
