package com.techentrance.languageapp.data

data class RegisterRequest(
    val name: String,
    val email: String,
    val phone: String?,
    val password: String,
    val preferred_language: String,
)

data class LoginRequest(
    val email: String,
    val password: String,
)

data class UpdateProfileRequest(
    val preferred_language: String? = null,
    val phone: String? = null,
    val fcm_token: String? = null,
    val name: String? = null,
)

/** Sent to POST /auth/firebase after any Firebase sign-in (email, Google, mobile OTP). */
data class FirebaseLoginRequest(
    val id_token: String,
    val name: String? = null,
    val preferred_language: String? = null,
)

data class FirebaseLoginResponse(
    val access_token: String,
    val token_type: String,
    val user: UserResponse,
    val is_new_user: Boolean = false,
    val needs_profile: Boolean = false,
    val needs_phone: Boolean = false,
)

data class InitiateCallRequest(
    val callee_phone: String,
    val caller_language: String,
)

data class UserResponse(
    val id: Int,
    val name: String,
    val email: String?,                 // null for mobile-number-only accounts
    val phone: String?,
    val preferred_language: String,
    val created_at: String,
    val phone_verified: Boolean = false,
    val auth_provider: String = "legacy",   // legacy | password | google.com | phone
    val balance_seconds: Int = 0,           // minutes left, in seconds
)

/** What the server shows about another user: enough to call them, never their email or number. */
data class PublicUserResponse(
    val id: Int,
    val name: String,
    val preferred_language: String,
)

data class TokenResponse(
    val access_token: String,
    val token_type: String,
    val user: UserResponse,
)

data class CallResponse(
    val room_id: String,
    val callee_name: String,
    val callee_language: String,
    val message: String,
)

data class PendingCall(
    val call_id: Int,
    val room_id: String,
    val from_name: String,
    val from_language: String,
)

data class PendingCallsResponse(
    val calls: List<PendingCall>,
)

data class CallRecordRequest(
    val room_id: String,
    val caller_id: Int,
    val callee_id: Int,
    val caller_name: String,
    val callee_name: String,
    val caller_language: String,
    val callee_language: String,
    val duration_seconds: Int = 0,
    val status: String = "completed",
)

data class CallHistoryItem(
    val id: Int,
    val room_id: String,
    val other_name: String,
    val other_language: String,
    val my_language: String,
    val direction: String,        // "incoming" or "outgoing"
    val duration_seconds: Int,
    val status: String = "completed",   // completed | missed | timeout
    val started_at: String,
    val other_phone: String? = null,
)

data class CallHistoryResponse(
    val history: List<CallHistoryItem>,
)

data class ChangePasswordRequest(
    val current_password: String,
    val new_password: String,
)

data class ChangePasswordResponse(
    val status: String,
    val new_token: String,
)

/** A minute pack on sale. Its price comes from Google Play (set in Play Console), not from here. */
data class MinutePack(
    val product_id: String,
    val minutes: Int,
)

/** One change to your minutes: free minutes, a purchase, or a call. */
data class WalletHistoryItem(
    val kind: String,      // free | purchase | call | test | adjustment
    val seconds: Int,      // + added, − used
    val label: String,     // "Call to Priya", "Bought 30 minutes"
    val at: String,
)

data class WalletResponse(
    val balance_seconds: Int,
    val billing_enabled: Boolean,
    val free_minutes: Int,
    val packs: List<MinutePack>,
    val purchases_enabled: Boolean,    // false: the server can't check Google Play purchases yet
    val test_credits: Boolean,         // development server: free test top-ups allowed
    val play_account_id: String,       // given to Google Play with each purchase
    val history: List<WalletHistoryItem>,
    val added_seconds: Int = 0,        // after a purchase: what it added (0 if it was counted before)
    val already_added: Boolean = false,
)

data class PlayPurchaseRequest(
    val product_id: String,
    val purchase_token: String,
)

data class TestCreditRequest(
    val minutes: Int = 10,
)

/** "12 min", "1 min", "45 sec": what's left, for buttons and the call screen. */
fun minutesLeftText(seconds: Int): String = when {
    seconds >= 60 -> "${seconds / 60} min"
    seconds > 0 -> "$seconds sec"
    else -> "0 min"
}

data class BlockedUsersResponse(
    val blocked: List<String>,
)

val INDIAN_LANGUAGES = listOf(
    "hindi", "kannada", "tamil", "telugu", "bengali",
    "marathi", "gujarati", "malayalam", "punjabi",
    "urdu", "nepali",
    // coming soon (kept last so they sit together at the bottom of the picker)
    "odia", "assamese", "sindhi", "maithili", "konkani", "sanskrit",
)

/**
 * Not usable in calls yet: the speech recognition we use can't understand them (it turns the
 * speech into English nonsense). Shown greyed out with "(coming soon)"; the server refuses them
 * too. Same list as COMING_SOON in backend/languages.py.
 */
val COMING_SOON_LANGUAGES = setOf("odia", "assamese", "maithili", "konkani", "sindhi", "sanskrit")

val LANGUAGE_LABELS = mapOf(
    "hindi"     to "Hindi — हिन्दी",
    "kannada"   to "Kannada — ಕನ್ನಡ",
    "tamil"     to "Tamil — தமிழ்",
    "telugu"    to "Telugu — తెలుగు",
    "bengali"   to "Bengali — বাংলা",
    "marathi"   to "Marathi — मराठी",
    "gujarati"  to "Gujarati — ગુજરાતી",
    "malayalam" to "Malayalam — മലയാളം",
    "punjabi"   to "Punjabi — ਪੰਜਾਬੀ",
    "odia"      to "Odia — ଓଡ଼ିଆ",
    "urdu"      to "Urdu — اردو",
    "assamese"  to "Assamese — অসমীয়া",
    "nepali"    to "Nepali — नेपाली",
    "sindhi"    to "Sindhi — سنڌي",
    "maithili"  to "Maithili — मैथिली",
    "konkani"   to "Konkani — कोंकणी",
    "sanskrit"  to "Sanskrit — संस्कृतम्",
)
