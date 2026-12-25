class RegisterRequest {
  final String name, email, password, preferredLanguage;
  final String? phone;
  const RegisterRequest({required this.name, required this.email, required this.password, required this.preferredLanguage, this.phone});
  Map<String, dynamic> toJson() => {'name': name, 'email': email, 'password': password, 'preferred_language': preferredLanguage, if (phone != null) 'phone': phone};
}

class LoginRequest {
  final String email, password;
  const LoginRequest({required this.email, required this.password});
  Map<String, dynamic> toJson() => {'email': email, 'password': password};
}

class UserResponse {
  final int id;
  final String name, email, preferredLanguage, createdAt;
  final String? phone;
  const UserResponse({required this.id, required this.name, required this.email, required this.preferredLanguage, required this.createdAt, this.phone});
  factory UserResponse.fromJson(Map<String, dynamic> j) => UserResponse(
    id: j['id'], name: j['name'], email: j['email'],
    phone: j['phone'], preferredLanguage: j['preferred_language'], createdAt: j['created_at'],
  );
}

class TokenResponse {
  final String accessToken, tokenType;
  final UserResponse user;
  const TokenResponse({required this.accessToken, required this.tokenType, required this.user});
  factory TokenResponse.fromJson(Map<String, dynamic> j) => TokenResponse(
    accessToken: j['access_token'], tokenType: j['token_type'], user: UserResponse.fromJson(j['user']),
  );
}

class CallResponse {
  final String roomId, calleeName, calleeLanguage, message;
  const CallResponse({required this.roomId, required this.calleeName, required this.calleeLanguage, required this.message});
  factory CallResponse.fromJson(Map<String, dynamic> j) => CallResponse(
    roomId: j['room_id'], calleeName: j['callee_name'], calleeLanguage: j['callee_language'], message: j['message'],
  );
}

class PendingCall {
  final int callId;
  final String roomId, fromName, fromLanguage;
  const PendingCall({required this.callId, required this.roomId, required this.fromName, required this.fromLanguage});
  factory PendingCall.fromJson(Map<String, dynamic> j) => PendingCall(
    callId: j['call_id'], roomId: j['room_id'], fromName: j['from_name'], fromLanguage: j['from_language'],
  );
}

class CallHistoryItem {
  final int id, durationSeconds;
  final String roomId, otherName, otherLanguage, myLanguage, direction, status, startedAt;
  const CallHistoryItem({
    required this.id, required this.roomId, required this.otherName, required this.otherLanguage,
    required this.myLanguage, required this.direction, required this.status,
    required this.durationSeconds, required this.startedAt,
  });
  factory CallHistoryItem.fromJson(Map<String, dynamic> j) => CallHistoryItem(
    id: j['id'], roomId: j['room_id'], otherName: j['other_name'], otherLanguage: j['other_language'],
    myLanguage: j['my_language'], direction: j['direction'], status: j['status'] ?? 'completed',
    durationSeconds: j['duration_seconds'], startedAt: j['started_at'],
  );
  bool get isMissed => status == 'missed' || status == 'timeout';
}

class ChangePasswordRequest {
  final String currentPassword, newPassword;
  const ChangePasswordRequest({required this.currentPassword, required this.newPassword});
  Map<String, dynamic> toJson() => {'current_password': currentPassword, 'new_password': newPassword};
}
