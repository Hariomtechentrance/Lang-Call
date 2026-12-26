package com.techentrance.languageapp

import android.graphics.Color
import android.os.Bundle
import android.util.Log
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.android.billingclient.api.BillingClient.BillingResponseCode
import com.android.billingclient.api.BillingResult
import com.android.billingclient.api.ProductDetails
import com.android.billingclient.api.Purchase
import com.google.android.material.button.MaterialButton
import com.techentrance.languageapp.billing.PlayBilling
import com.techentrance.languageapp.data.*
import com.techentrance.languageapp.databinding.ActivityWalletBinding
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.text.NumberFormat
import java.text.SimpleDateFormat
import java.util.Currency
import java.util.Locale
import java.util.TimeZone

/**
 * Minutes: what's left, minute packs to buy on Google Play, and what used them.
 * Calls you make use minutes (per second, only while both people are connected); answering is free.
 */
class WalletActivity : AppCompatActivity() {

    companion object {
        /** Why this screen was opened (e.g. the minutes ran out), shown at the top. */
        const val EXTRA_REASON = "reason"
        private const val TAG = "WalletActivity"
    }

    private lateinit var binding: ActivityWalletBinding
    private lateinit var session: SessionManager
    private lateinit var billing: PlayBilling
    private var wallet: WalletResponse? = null
    private var reason: String? = null             // why this screen was opened; stays above other notes
    private val sending = mutableSetOf<String>()   // purchase tokens on their way to the server

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityWalletBinding.inflate(layoutInflater)
        setContentView(binding.root)
        supportActionBar?.hide()
        session = SessionManager(this)

        binding.btnBack.setOnClickListener { finish() }
        binding.btnTestMinutes.setOnClickListener { addTestMinutes() }
        reason = intent.getStringExtra(EXTRA_REASON)
        showStatus(null)

        billing = PlayBilling(this) { result, purchases -> runOnUiThread { onPurchasesUpdated(result, purchases) } }
        lifecycleScope.launch { load() }
    }

    override fun onDestroy() {
        super.onDestroy()
        if (::billing.isInitialized) billing.close()
    }

    // ── Loading ──────────────────────────────────────────────────────────────

    private suspend fun load() {
        binding.walletProgress.visibility = View.VISIBLE
        val w = try {
            RetrofitClient.api.getWallet(session.bearerToken).let { if (it.isSuccessful) it.body() else null }
        } catch (e: Exception) { null }
        if (w == null) {
            binding.walletProgress.visibility = View.GONE
            showStatus("Can't reach LangCall. Check your internet connection and try again.")
            return
        }
        show(w)
        binding.btnTestMinutes.visibility = if (BuildConfig.DEBUG && w.test_credits) View.VISIBLE else View.GONE

        val playReady = w.billing_enabled && w.purchases_enabled && billing.connect()
        if (playReady) finishUnfinishedPurchases()
        showPacks(w, playReady)
        binding.walletProgress.visibility = View.GONE
    }

    private fun show(w: WalletResponse) {
        wallet = w
        binding.tvBalance.text = if (w.billing_enabled) "${minutesLeftText(w.balance_seconds)} left" else "Free calls"
        binding.tvBalanceNote.text = if (w.billing_enabled)
            "Calls you make use your minutes, by the second. Answering calls is always free."
        else "Calls don't use minutes right now."

        binding.historyContainer.removeAllViews()
        if (w.history.isEmpty()) binding.historyContainer.addView(row("Nothing yet", "", ""))
        for (h in w.history) binding.historyContainer.addView(row(h.label, amount(h.seconds), day(h.at)))
    }

    private suspend fun showPacks(w: WalletResponse, playReady: Boolean) {
        binding.packsContainer.removeAllViews()
        when {
            !w.billing_enabled -> return
            !w.purchases_enabled -> { showStatus("Buying minutes isn't available yet — it's coming soon."); return }
            !playReady -> { showStatus("Buying minutes needs the Google Play Store app, signed in, on this phone."); return }
        }
        val products = billing.productDetails(w.packs.map { it.product_id })
        if (products.isEmpty()) {
            // Products not set up in Play Console, or this copy wasn't installed from Google Play
            showStatus("Minute packs can't be bought in this copy of LangCall. Install it from Google Play to buy minutes.")
            return
        }
        for (pack in w.packs) {
            val product = products.firstOrNull { it.productId == pack.product_id } ?: continue
            binding.packsContainer.addView(MaterialButton(this).apply {
                text = "${pack.minutes} minutes  ·  ${PlayBilling.price(product)}${perMinute(product, pack.minutes)}"
                isAllCaps = false
                textSize = 15f
                cornerRadius = dp(12)
                setOnClickListener { buy(product) }
                layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(56)).apply {
                    bottomMargin = dp(8)
                }
            })
        }
    }

    // ── Buying ───────────────────────────────────────────────────────────────

    private fun buy(product: ProductDetails) {
        val w = wallet ?: return
        showStatus(null)
        val result = billing.buy(this, product, w.play_account_id)
        if (result.responseCode != BillingResponseCode.OK) {
            showStatus("Couldn't open Google Play (${result.debugMessage.ifEmpty { "code ${result.responseCode}" }}). Please try again.")
        }
    }

    private fun onPurchasesUpdated(result: BillingResult, purchases: List<Purchase>) {
        when (result.responseCode) {
            BillingResponseCode.OK -> purchases.forEach { p -> lifecycleScope.launch { send(p) } }
            BillingResponseCode.USER_CANCELED -> {}
            // A pack paid for earlier but not added yet (the app closed): add it now
            BillingResponseCode.ITEM_ALREADY_OWNED -> lifecycleScope.launch { finishUnfinishedPurchases() }
            else -> showStatus("The purchase didn't complete (${result.debugMessage.ifEmpty { "code ${result.responseCode}" }}). Please try again.")
        }
    }

    private suspend fun finishUnfinishedPurchases() {
        for (p in billing.unfinishedPurchases()) send(p)
    }

    /** Hands a Google Play purchase to the server (which checks it with Google), then consumes it. */
    private suspend fun send(p: Purchase) {
        if (p.purchaseState == Purchase.PurchaseState.PENDING) {
            showStatus("Your payment is still going through. The minutes will be added as soon as it completes.")
            return
        }
        if (p.purchaseState != Purchase.PurchaseState.PURCHASED) return
        val product = p.products.firstOrNull() ?: return
        if (!sending.add(p.purchaseToken)) return
        try {
            val resp = RetrofitClient.api.addPlayPurchase(session.bearerToken, PlayPurchaseRequest(product, p.purchaseToken))
            val body = resp.body()
            when {
                resp.code() == 202 ->
                    showStatus("Your payment is still going through. The minutes will be added as soon as it completes.")
                resp.isSuccessful && body != null -> {
                    billing.consume(p)            // the server has added it: this pack can be bought again
                    show(body)
                    if (body.added_seconds > 0) {
                        reason = null          // "you ran out" no longer applies
                        showStatus(null)
                        Toast.makeText(this, "${body.added_seconds / 60} minutes added ✓", Toast.LENGTH_LONG).show()
                    }
                }
                resp.code() in 400..499 -> showStatus(errorText(resp.errorBody()?.string()))
                else -> showStatus(notYetAdded())
            }
        } catch (e: Exception) {
            Log.w(TAG, "Could not send purchase: ${e.message}")
            showStatus(notYetAdded())
        } finally {
            sending.remove(p.purchaseToken)
        }
    }

    private fun notYetAdded() =
        "Your payment went through, but the minutes couldn't be added just now. " +
            "Open this screen again in a little while and they will be."

    private fun addTestMinutes() {
        binding.btnTestMinutes.isEnabled = false
        lifecycleScope.launch {
            try {
                val resp = RetrofitClient.api.addTestMinutes(session.bearerToken, TestCreditRequest(10))
                if (resp.isSuccessful && resp.body() != null) {
                    show(resp.body()!!)
                    Toast.makeText(this@WalletActivity, "10 test minutes added", Toast.LENGTH_SHORT).show()
                } else showStatus(errorText(resp.errorBody()?.string()))
            } catch (_: Exception) {
                showStatus("Can't reach LangCall. Check your internet connection.")
            } finally {
                binding.btnTestMinutes.isEnabled = true
            }
        }
    }

    // ── Helpers ──────────────────────────────────────────────────────────────

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    private fun showStatus(msg: String?) {
        val text = listOfNotNull(reason, msg?.takeIf { it.isNotEmpty() }).joinToString("\n\n")
        binding.tvWalletStatus.text = text
        binding.tvWalletStatus.visibility = if (text.isEmpty()) View.GONE else View.VISIBLE
    }

    private fun row(label: String, amount: String, day: String): View =
        LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(8), 0, dp(8))
            addView(TextView(context).apply {
                text = if (day.isEmpty()) label else "$label\n$day"
                setTextColor(Color.WHITE)
                textSize = 14f
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            })
            addView(TextView(context).apply {
                text = amount
                textSize = 14f
                setTextColor(if (amount.startsWith("+")) Color.parseColor("#FF4CAF50") else Color.parseColor("#B3FFFFFF"))
            })
        }

    /** +30 min, −2 min 05 s, −45 s */
    private fun amount(seconds: Int): String {
        if (seconds == 0) return ""
        val sign = if (seconds > 0) "+" else "−"
        val s = kotlin.math.abs(seconds)
        return when {
            s < 60 -> "$sign$s s"
            s % 60 == 0 -> "$sign${s / 60} min"
            else -> "$sign${s / 60} min ${"%02d".format(s % 60)} s"
        }
    }

    private fun day(iso: String): String = try {
        // The server's times are UTC: shown in the phone's own time zone
        val utc = SimpleDateFormat("yyyy-MM-dd'T'HH:mm", Locale.US).apply { timeZone = TimeZone.getTimeZone("UTC") }
        val parsed = utc.parse(iso.take(16))
        SimpleDateFormat("d MMM, h:mm a", Locale.getDefault()).format(parsed!!)
    } catch (_: Exception) { "" }

    /** "  (₹2.91/min)" from Google Play's price, so packs are easy to compare. */
    private fun perMinute(product: ProductDetails, minutes: Int): String = try {
        val offer = PlayBilling.offer(product) ?: return ""
        val format = NumberFormat.getCurrencyInstance(Locale("en", "IN")).apply {
            currency = Currency.getInstance(offer.priceCurrencyCode)
            maximumFractionDigits = 2
        }
        "  (${format.format(offer.priceAmountMicros / 1_000_000.0 / minutes)}/min)"
    } catch (_: Exception) { "" }

    private fun errorText(body: String?): String =
        try { JSONObject(body ?: "").getString("detail") } catch (_: Exception) { "Something went wrong. Please try again." }
}
