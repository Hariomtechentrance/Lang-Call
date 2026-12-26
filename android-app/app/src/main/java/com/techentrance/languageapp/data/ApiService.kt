package com.techentrance.languageapp.data

import retrofit2.Call
import retrofit2.Response
import retrofit2.http.*

interface ApiService {

    @POST("auth/register")
    suspend fun register(@Body body: RegisterRequest): Response<TokenResponse>

    @POST("auth/login")
    suspend fun login(@Body body: LoginRequest): Response<TokenResponse>

    /** Exchange a Firebase ID token for a LangCall session (also saves a newly verified phone). */
    @POST("auth/firebase")
    suspend fun firebaseLogin(@Body body: FirebaseLoginRequest): Response<FirebaseLoginResponse>

    /** Same as firebaseLogin, blocking: only for renewing an expired session from a background thread. */
    @POST("auth/firebase")
    fun firebaseLoginBlocking(@Body body: FirebaseLoginRequest): Call<FirebaseLoginResponse>

    @GET("users/me")
    suspend fun getMe(@Header("Authorization") token: String): Response<UserResponse>

    @PUT("users/me/profile")
    suspend fun updateProfile(
        @Header("Authorization") token: String,
        @Body body: UpdateProfileRequest,
    ): Response<UserResponse>

    @GET("users/phone/{phone}")
    suspend fun findByPhone(
        @Header("Authorization") token: String,
        @Path("phone") phone: String,
    ): Response<PublicUserResponse>

    /** Deletes the LangCall account and its data on the server (204 No Content). */
    @DELETE("users/me")
    suspend fun deleteAccount(
        @Header("Authorization") token: String,
    ): Response<Unit>

    @POST("call/initiate")
    suspend fun initiateCall(
        @Header("Authorization") token: String,
        @Body body: InitiateCallRequest,
    ): Response<CallResponse>

    @GET("call/pending")
    suspend fun getPendingCalls(
        @Header("Authorization") token: String,
    ): Response<PendingCallsResponse>

    @POST("call/answer/{callId}")
    suspend fun answerCall(
        @Header("Authorization") token: String,
        @Path("callId") callId: Int,
    ): Response<Map<String, String>>

    /** Tells the caller straight away that this call was declined (204 No Content). */
    @POST("call/decline/{callId}")
    suspend fun declineCall(
        @Header("Authorization") token: String,
        @Path("callId") callId: Int,
    ): Response<Unit>

    @POST("auth/logout")
    suspend fun logout(
        @Header("Authorization") token: String,
    ): Response<Map<String, String>>

    @PUT("auth/change-password")
    suspend fun changePassword(
        @Header("Authorization") token: String,
        @Body body: ChangePasswordRequest,
    ): Response<ChangePasswordResponse>

    @POST("users/block/{phone}")
    suspend fun blockUser(
        @Header("Authorization") token: String,
        @Path("phone") phone: String,
    ): Response<Map<String, String>>

    @DELETE("users/block/{phone}")
    suspend fun unblockUser(
        @Header("Authorization") token: String,
        @Path("phone") phone: String,
    ): Response<Map<String, String>>

    @GET("users/blocked")
    suspend fun getBlockedUsers(
        @Header("Authorization") token: String,
    ): Response<BlockedUsersResponse>

    @POST("call/record")
    suspend fun saveCallRecord(
        @Header("Authorization") token: String,
        @Body body: CallRecordRequest,
    ): Response<Map<String, String>>

    @GET("call/history")
    suspend fun getCallHistory(
        @Header("Authorization") token: String,
    ): Response<CallHistoryResponse>

    /** Minutes left, packs on sale, and recent changes. */
    @GET("wallet")
    suspend fun getWallet(
        @Header("Authorization") token: String,
    ): Response<WalletResponse>

    /**
     * Adds the minutes of a Google Play purchase; the server checks it with Google first.
     * 200 = added (or added before), 202 = payment still pending, 400 = not a valid purchase,
     * 503 = couldn't check right now (try again later; the purchase is kept until then).
     */
    @POST("wallet/google-play")
    suspend fun addPlayPurchase(
        @Header("Authorization") token: String,
        @Body body: PlayPurchaseRequest,
    ): Response<WalletResponse>

    /** Development servers only: free minutes for trying calls without Google Play. */
    @POST("wallet/test-credit")
    suspend fun addTestMinutes(
        @Header("Authorization") token: String,
        @Body body: TestCreditRequest,
    ): Response<WalletResponse>
}
