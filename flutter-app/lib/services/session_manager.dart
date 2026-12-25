import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import '../models/auth_models.dart';

class SessionManager {
  static const _storage = FlutterSecureStorage(
    aOptions: AndroidOptions(encryptedSharedPreferences: true),
    iOptions: IOSOptions(accessibility: KeychainAccessibility.first_unlock),
  );

  static const _kToken = 'token';
  static const _kUserId = 'user_id';
  static const _kName = 'name';
  static const _kEmail = 'email';
  static const _kPhone = 'phone';
  static const _kLanguage = 'language';
  static const _kServerUrl = 'server_url';

  Future<String?> get token => _storage.read(key: _kToken);
  Future<void> setToken(String v) => _storage.write(key: _kToken, value: v);

  Future<int?> get userId async {
    final v = await _storage.read(key: _kUserId);
    return v == null ? null : int.tryParse(v);
  }

  Future<String?> get userName => _storage.read(key: _kName);
  Future<String?> get userEmail => _storage.read(key: _kEmail);
  Future<String?> get userPhone => _storage.read(key: _kPhone);
  Future<String?> get userLanguage async => (await _storage.read(key: _kLanguage)) ?? 'hindi';
  Future<String?> get serverUrl => _storage.read(key: _kServerUrl);
  Future<void> setServerUrl(String v) => _storage.write(key: _kServerUrl, value: v);

  Future<bool> get isLoggedIn async => (await token) != null;

  Future<String> get bearerToken async => 'Bearer ${(await token) ?? ''}';

  Future<void> save(TokenResponse r) async {
    await Future.wait([
      _storage.write(key: _kToken, value: r.accessToken),
      _storage.write(key: _kUserId, value: r.user.id.toString()),
      _storage.write(key: _kName, value: r.user.name),
      _storage.write(key: _kEmail, value: r.user.email),
      _storage.write(key: _kPhone, value: r.user.phone ?? ''),
      _storage.write(key: _kLanguage, value: r.user.preferredLanguage),
    ]);
  }

  Future<void> clear() => _storage.deleteAll();
}
