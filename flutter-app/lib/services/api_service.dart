import 'package:dio/dio.dart';
import '../constants.dart';
import '../models/auth_models.dart';
import 'session_manager.dart';

class ApiService {
  late Dio _dio;
  final SessionManager session;

  ApiService(this.session) {
    _dio = Dio(BaseOptions(
      baseUrl: kDefaultServerUrl,
      connectTimeout: const Duration(seconds: 15),
      receiveTimeout: const Duration(seconds: 15),
    ));
  }

  void configure(String baseUrl) {
    _dio.options.baseUrl = baseUrl;
  }

  Future<Map<String, String>> get _authHeader async => {'Authorization': await session.bearerToken};

  // ── Auth ──────────────────────────────────────────────────────────────────

  Future<TokenResponse> register(RegisterRequest req) async {
    final r = await _dio.post('/auth/register', data: req.toJson());
    return TokenResponse.fromJson(r.data);
  }

  Future<TokenResponse> login(LoginRequest req) async {
    final r = await _dio.post('/auth/login', data: req.toJson());
    return TokenResponse.fromJson(r.data);
  }

  Future<void> logout() async {
    try {
      await _dio.post('/auth/logout', options: Options(headers: await _authHeader));
    } catch (_) {}
  }

  Future<Map<String, dynamic>> changePassword(ChangePasswordRequest req) async {
    final r = await _dio.put('/auth/change-password',
      data: req.toJson(), options: Options(headers: await _authHeader));
    return r.data;
  }

  // ── Users ─────────────────────────────────────────────────────────────────

  Future<UserResponse> getMe() async {
    final r = await _dio.get('/users/me', options: Options(headers: await _authHeader));
    return UserResponse.fromJson(r.data);
  }

  Future<UserResponse> findByPhone(String phone) async {
    final r = await _dio.get('/users/phone/$phone', options: Options(headers: await _authHeader));
    return UserResponse.fromJson(r.data);
  }

  Future<void> blockUser(String phone) async {
    await _dio.post('/users/block/$phone', options: Options(headers: await _authHeader));
  }

  // ── Calls ─────────────────────────────────────────────────────────────────

  Future<CallResponse> initiateCall(String calleePhone, String callerLanguage) async {
    final r = await _dio.post('/call/initiate',
      data: {'callee_phone': calleePhone, 'caller_language': callerLanguage},
      options: Options(headers: await _authHeader));
    return CallResponse.fromJson(r.data);
  }

  Future<List<PendingCall>> getPendingCalls() async {
    final r = await _dio.get('/call/pending', options: Options(headers: await _authHeader));
    return (r.data['calls'] as List).map((e) => PendingCall.fromJson(e)).toList();
  }

  Future<void> answerCall(int callId) async {
    await _dio.post('/call/answer/$callId', options: Options(headers: await _authHeader));
  }

  Future<void> saveCallRecord({
    required String roomId, required int calleeId,
    required String calleeName, required String calleeLanguage,
    required int durationSeconds, required String callerLanguage,
    String status = 'completed',   // completed | missed | timeout
  }) async {
    final userId = await session.userId;
    final userName = await session.userName;
    if (userId == null) return;
    try {
      await _dio.post('/call/record',
        data: {
          'room_id': roomId, 'caller_id': userId, 'callee_id': calleeId,
          'caller_name': userName ?? '', 'callee_name': calleeName,
          'caller_language': callerLanguage, 'callee_language': calleeLanguage,
          'duration_seconds': durationSeconds,
          'status': status,
        },
        options: Options(headers: await _authHeader));
    } catch (_) {}
  }

  Future<List<CallHistoryItem>> getCallHistory() async {
    final r = await _dio.get('/call/history', options: Options(headers: await _authHeader));
    return (r.data['history'] as List).map((e) => CallHistoryItem.fromJson(e)).toList();
  }

  String errorMessage(Object e) {
    if (e is DioException) {
      final data = e.response?.data;
      if (data is Map && data['detail'] != null) return data['detail'].toString();
      if (e.response?.statusCode == 429) return 'Too many attempts. Try again later.';
      if (e.type == DioExceptionType.connectionTimeout ||
          e.type == DioExceptionType.connectionError) return 'Cannot connect to server';
    }
    return e.toString();
  }
}
