import 'package:flutter/material.dart';
import '../constants.dart';
import '../models/auth_models.dart';
import '../services/api_service.dart';
import '../services/session_manager.dart';
import '../theme/app_theme.dart';
import 'home_screen.dart';
import 'login_screen.dart';

class RegisterScreen extends StatefulWidget {
  const RegisterScreen({super.key});
  @override
  State<RegisterScreen> createState() => _RegisterScreenState();
}

class _RegisterScreenState extends State<RegisterScreen> {
  final _nameCtrl = TextEditingController();
  final _emailCtrl = TextEditingController();
  final _phoneCtrl = TextEditingController();
  final _passCtrl = TextEditingController();
  final _session = SessionManager();
  bool _loading = false;
  String? _error;
  String _language = 'hindi';

  late final ApiService _api = ApiService(_session);

  Future<void> _register() async {
    final name = _nameCtrl.text.trim();
    final email = _emailCtrl.text.trim();
    final phone = _phoneCtrl.text.trim();
    final pass = _passCtrl.text;

    if (name.isEmpty || email.isEmpty || pass.isEmpty) {
      setState(() => _error = 'Name, email and password are required'); return;
    }
    if (pass.length < 8) { setState(() => _error = 'Password must be at least 8 characters'); return; }
    if (!pass.contains(RegExp(r'[0-9]'))) { setState(() => _error = 'Password must contain at least one number'); return; }

    setState(() { _loading = true; _error = null; });
    try {
      final resp = await _api.register(RegisterRequest(
        name: name, email: email, phone: phone.isEmpty ? null : phone,
        password: pass, preferredLanguage: _language,
      ));
      await _session.save(resp);
      if (!mounted) return;
      Navigator.of(context).pushReplacement(MaterialPageRoute(builder: (_) => const HomeScreen()));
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
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const SizedBox(height: 24),
              const Text('Create Account', style: TextStyle(fontSize: 28, fontWeight: FontWeight.bold, color: Colors.white)),
              const Text('Join LangCall and break language barriers', style: TextStyle(color: Colors.white60)),
              const SizedBox(height: 32),

              if (_error != null) ...[
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(color: kRed.withAlpha(30), borderRadius: BorderRadius.circular(8),
                    border: Border.all(color: kRed.withAlpha(80))),
                  child: Text(_error!, style: const TextStyle(color: kRed)),
                ),
                const SizedBox(height: 16),
              ],

              _field(_nameCtrl, 'Full name', Icons.person_outline),
              const SizedBox(height: 14),
              _field(_emailCtrl, 'Email address', Icons.email_outlined, type: TextInputType.emailAddress),
              const SizedBox(height: 14),
              _field(_phoneCtrl, 'Phone (optional, for receiving calls)', Icons.phone_outlined, type: TextInputType.phone),
              const SizedBox(height: 14),
              _field(_passCtrl, 'Password (8+ chars, 1 number)', Icons.lock_outline, obscure: true),
              const SizedBox(height: 14),

              // Language picker
              DropdownButtonFormField<String>(
                initialValue: _language,
                dropdownColor: kCard,
                style: const TextStyle(color: Colors.white),
                decoration: InputDecoration(
                  labelText: 'Your language',
                  labelStyle: const TextStyle(color: Colors.white54),
                  prefixIcon: const Icon(Icons.language, color: Colors.white38),
                  filled: true, fillColor: kCard,
                  border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
                  focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: kPrimary)),
                ),
                items: languageMenuItems(),
                onChanged: (v) { if (v != null) setState(() => _language = v); },
              ),
              const SizedBox(height: 28),

              ElevatedButton(
                onPressed: _loading ? null : _register,
                child: _loading
                    ? const SizedBox(height: 20, width: 20, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                    : const Text('Create Account'),
              ),
              const SizedBox(height: 16),
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  const Text('Already have an account? ', style: TextStyle(color: Colors.white60)),
                  GestureDetector(
                    onTap: () => Navigator.of(context).pushReplacement(MaterialPageRoute(builder: (_) => const LoginScreen())),
                    child: const Text('Sign In', style: TextStyle(color: kPrimaryLight, fontWeight: FontWeight.bold)),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _field(TextEditingController ctrl, String label, IconData icon,
      {TextInputType type = TextInputType.text, bool obscure = false}) {
    return TextField(
      controller: ctrl, keyboardType: type, obscureText: obscure,
      style: const TextStyle(color: Colors.white),
      decoration: InputDecoration(
        labelText: label, labelStyle: const TextStyle(color: Colors.white54),
        prefixIcon: Icon(icon, color: Colors.white38),
        filled: true, fillColor: kCard,
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
        focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: kPrimary)),
      ),
    );
  }
}
