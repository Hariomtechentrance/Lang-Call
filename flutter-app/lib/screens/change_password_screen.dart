import 'package:flutter/material.dart';
import '../models/auth_models.dart';
import '../services/api_service.dart';
import '../services/session_manager.dart';
import '../theme/app_theme.dart';

class ChangePasswordScreen extends StatefulWidget {
  const ChangePasswordScreen({super.key});
  @override
  State<ChangePasswordScreen> createState() => _ChangePasswordScreenState();
}

class _ChangePasswordScreenState extends State<ChangePasswordScreen> {
  final _currentCtrl = TextEditingController();
  final _newCtrl = TextEditingController();
  final _confirmCtrl = TextEditingController();
  final _session = SessionManager();
  late final ApiService _api = ApiService(_session);
  bool _loading = false;
  String? _error;

  Future<void> _change() async {
    final current = _currentCtrl.text;
    final newPass = _newCtrl.text;
    final confirm = _confirmCtrl.text;

    if (current.isEmpty || newPass.isEmpty || confirm.isEmpty) {
      setState(() => _error = 'Please fill all fields'); return;
    }
    if (newPass.length < 8) { setState(() => _error = 'New password must be at least 8 characters'); return; }
    if (!newPass.contains(RegExp(r'[0-9]'))) { setState(() => _error = 'New password must contain at least one number'); return; }
    if (newPass != confirm) { setState(() => _error = 'New passwords do not match'); return; }
    if (current == newPass) { setState(() => _error = 'New password must be different'); return; }

    setState(() { _loading = true; _error = null; });
    try {
      final data = await _api.changePassword(ChangePasswordRequest(currentPassword: current, newPassword: newPass));
      final newToken = data['new_token'] as String?;
      if (newToken != null) await _session.setToken(newToken);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Password changed ✓')));
      Navigator.of(context).pop();
    } catch (e) {
      setState(() => _error = _api.errorMessage(e));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: kBg,
      appBar: AppBar(title: const Text('Change Password'), backgroundColor: kBg),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'After changing your password, all other devices will be logged out automatically.',
              style: TextStyle(color: Colors.white60, fontSize: 13),
            ),
            const SizedBox(height: 24),

            if (_error != null) ...[
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(color: kRed.withAlpha(30), borderRadius: BorderRadius.circular(8),
                  border: Border.all(color: kRed.withAlpha(80))),
                child: Text(_error!, style: const TextStyle(color: kRed)),
              ),
              const SizedBox(height: 16),
            ],

            _passField(_currentCtrl, 'Current password'),
            const SizedBox(height: 14),
            _passField(_newCtrl, 'New password (8+ chars, 1 number)'),
            const SizedBox(height: 14),
            _passField(_confirmCtrl, 'Confirm new password'),
            const SizedBox(height: 28),

            ElevatedButton(
              onPressed: _loading ? null : _change,
              child: _loading
                  ? const SizedBox(height: 20, width: 20, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                  : const Text('Change Password'),
            ),
          ],
        ),
      ),
    );
  }

  Widget _passField(TextEditingController ctrl, String label) {
    return TextField(
      controller: ctrl, obscureText: true,
      style: const TextStyle(color: Colors.white),
      decoration: InputDecoration(
        labelText: label, labelStyle: const TextStyle(color: Colors.white54),
        prefixIcon: const Icon(Icons.lock_outline, color: Colors.white38),
        filled: true, fillColor: kCard,
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
        focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: kPrimary)),
      ),
    );
  }
}
