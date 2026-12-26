package com.techentrance.languageapp.billing

import android.app.Activity
import android.content.Context
import com.android.billingclient.api.BillingClient
import com.android.billingclient.api.BillingClient.BillingResponseCode
import com.android.billingclient.api.BillingClientStateListener
import com.android.billingclient.api.BillingFlowParams
import com.android.billingclient.api.BillingResult
import com.android.billingclient.api.ConsumeParams
import com.android.billingclient.api.PendingPurchasesParams
import com.android.billingclient.api.ProductDetails
import com.android.billingclient.api.Purchase
import com.android.billingclient.api.QueryProductDetailsParams
import com.android.billingclient.api.QueryPurchasesParams
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlin.coroutines.resume

/**
 * Google Play Billing for minute packs (one-time, consumable products).
 *
 * The flow, and why: Google Play takes the payment → [onPurchases] hands the purchase to the
 * caller, who sends its token to the server → the server checks it with Google and adds the
 * minutes → only then is it [consume]d, which lets the same pack be bought again. If the app
 * closes in between, [unfinishedPurchases] finds it next time, so a paid purchase is never lost.
 * (Google refunds purchases that are neither consumed nor acknowledged within 3 days.)
 */
class PlayBilling(
    context: Context,
    private val onPurchases: (BillingResult, List<Purchase>) -> Unit,
) {
    private val client: BillingClient = BillingClient.newBuilder(context.applicationContext)
        .setListener { result, purchases -> onPurchases(result, purchases.orEmpty()) }
        .enablePendingPurchases(PendingPurchasesParams.newBuilder().enableOneTimeProducts().build())
        .enableAutoServiceReconnection()
        .build()

    /** False where Google Play can't take payments (no Play Store app, emulator without Play, …). */
    suspend fun connect(): Boolean = suspendCancellableCoroutine { cont ->
        client.startConnection(object : BillingClientStateListener {
            override fun onBillingSetupFinished(result: BillingResult) {
                if (cont.isActive) cont.resume(result.responseCode == BillingResponseCode.OK)
            }

            override fun onBillingServiceDisconnected() {
                if (cont.isActive) cont.resume(false)
            }
        })
    }

    /** The packs as Google Play sells them (with the buyer's local price). Unknown ids are left out. */
    suspend fun productDetails(productIds: List<String>): List<ProductDetails> {
        if (productIds.isEmpty()) return emptyList()
        val params = QueryProductDetailsParams.newBuilder().setProductList(productIds.map {
            QueryProductDetailsParams.Product.newBuilder()
                .setProductId(it)
                .setProductType(BillingClient.ProductType.INAPP)
                .build()
        }).build()
        return suspendCancellableCoroutine { cont ->
            client.queryProductDetailsAsync(params) { result, details ->
                if (cont.isActive) cont.resume(
                    if (result.responseCode == BillingResponseCode.OK) details.productDetailsList else emptyList()
                )
            }
        }
    }

    /** Opens Google Play's payment sheet. The result arrives in onPurchases. */
    fun buy(activity: Activity, product: ProductDetails, accountId: String): BillingResult {
        val item = BillingFlowParams.ProductDetailsParams.newBuilder().setProductDetails(product)
        offer(product)?.offerToken?.let { item.setOfferToken(it) }
        val params = BillingFlowParams.newBuilder()
            .setProductDetailsParamsList(listOf(item.build()))
            // Comes back on the purchase; the server only adds minutes to this account
            .setObfuscatedAccountId(accountId)
            .build()
        return client.launchBillingFlow(activity, params)
    }

    /** Purchases paid for but not yet consumed: the server may not have added their minutes. */
    suspend fun unfinishedPurchases(): List<Purchase> = suspendCancellableCoroutine { cont ->
        val params = QueryPurchasesParams.newBuilder().setProductType(BillingClient.ProductType.INAPP).build()
        client.queryPurchasesAsync(params) { result, purchases ->
            if (cont.isActive) cont.resume(
                if (result.responseCode == BillingResponseCode.OK) purchases.orEmpty() else emptyList()
            )
        }
    }

    /** Marks the purchase used up (call only after the server added its minutes). */
    suspend fun consume(purchase: Purchase): Boolean = suspendCancellableCoroutine { cont ->
        val params = ConsumeParams.newBuilder().setPurchaseToken(purchase.purchaseToken).build()
        client.consumeAsync(params) { result, _ ->
            if (cont.isActive) cont.resume(result.responseCode == BillingResponseCode.OK)
        }
    }

    fun close() = client.endConnection()

    companion object {
        fun offer(product: ProductDetails): ProductDetails.OneTimePurchaseOfferDetails? =
            product.oneTimePurchaseOfferDetailsList?.firstOrNull() ?: product.oneTimePurchaseOfferDetails

        fun price(product: ProductDetails): String = offer(product)?.formattedPrice ?: ""
    }
}
