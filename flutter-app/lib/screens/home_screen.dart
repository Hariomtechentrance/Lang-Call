import 'dart:async';
import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../constants.dart';
import '../models/auth_models.dart';
import '../services/api_service.dart';
import '../services/connectivity_service.dart';
import '../services/session_manager.dart';
import '../theme/app_theme.dart';
import 'call_screen.dart';
import 'call_history_screen.dart';
import 'change_password_screen.dart';
import 'login_screen.dart';

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key});
  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> with WidgetsBindingObserver {
  final _session = SessionManager();
  late final ApiService _api = ApiService(_session);
  final _connectivity = ConnectivityService();
  final _phoneCtrl = TextEditingController();

  String _myLanguage = 'hindi';
  String _userName = '';
  bool _online = true;
  bool _checking = false;
  bool _darkMode = true;

  StreamSubscription<bool>? _connSub;
  Timer? _pollTimer;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _init();
  }

  Future<void> _init() async {
    _myLanguage = await _session.userLanguage ?? 'hindi';
    _userName = await _session.userName ?? '';
    final prefs = await SharedPreferences.getInstance();
    _darkMode = prefs.getBool('dark_mode') ?? true;
    setState(() {});

    _online = await _connectivity.isOnline;
    setState(() {});

    _connSub = _connectivity.statusStream.listen((online) {
      if (mounted) setState(() => _online = online);
    });

    _pollTimer = Timer.periodic(const Duration(seconds: 8), (_) => _checkIncoming());
    _checkIncoming();
  }

  Future<void> _checkIncoming() async {
    try {
      final calls = await _api.getPendingCalls();
      if (calls.isNotEmpty && mounted) {
        final call = calls.first;
        _showIncomingDialog(call);
      }
    } catch (_) {}
  }

  void _showIncomingDialog(PendingCall call) {
    showDialog(
      context: context,
      barrierDismissible: false,
      builder: (_) => AlertDialog(
        backgroundColor: kCard,
        title: const Text('📞 Incoming Call', style: TextStyle(color: Colors.white)),
        content: Text(
          '${call.fromName} is calling\nLanguage: ${call.fromLanguage.capitalized}',
          style: const TextStyle(color: Colors.white70),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Decline', style: TextStyle(color: kRed)),
          ),
          ElevatedButton(
            onPressed: () {
              Navigator.pop(context);
              _joinCall(
                roomId: call.roomId,
                calleeName: call.fromName,
                calleeId: -1,
                calleeLanguage: call.fromLanguage,
                callId: call.callId,
              );
            },
            child: const Text('Answer'),
          ),
        ],
      ),
    );
  }

  Future<void> _makeCall() async {
    final phone = _phoneCtrl.text.trim();
    if (phone.isEmpty) {
      _snack('Enter the phone number to call');
      return;
    }
    setState(() => _checking = true);
    try {
      final resp = await _api.initiateCall(phone, _myLanguage);
      _phoneCtrl.clear();
      _joinCall(
        roomId: resp.roomId,
        calleeName: resp.calleeName,
        calleeId: -1,
        calleeLanguage: resp.calleeLanguage,
        callId: -1,
      );
    } catch (e) {
      _snack(_api.errorMessage(e));
    } finally {
      if (mounted) setState(() => _checking = false);
    }
  }

  void _joinCall({
    required String roomId, required String calleeName,
    required int calleeId, required String calleeLanguage, required int callId,
  }) {
    Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => CallScreen(
        roomId: roomId, myLanguage: _myLanguage,
        calleeName: calleeName, calleeId: calleeId,
        calleeLanguage: calleeLanguage, callId: callId,
      ),
    ));
  }

  Future<void> _logout() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        backgroundColor: kCard,
        title: const Text('Logout?', style: TextStyle(color: Colors.white)),
        content: const Text('Are you sure you want to logout?', style: TextStyle(color: Colors.white70)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          TextButton(onPressed: () => Navigator.pop(context, true), child: const Text('Logout', style: TextStyle(color: kRed))),
        ],
      ),
    );
    if (confirmed != true) return;
    await _api.logout();
    await _session.clear();
    if (!mounted) return;
    Navigator.of(context).pushReplacement(MaterialPageRoute(builder: (_) => const LoginScreen()));
  }

  void _snack(String msg) => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: kBg,
      appBar: AppBar(
        title: const Text('LangCall 🌏'),
        backgroundColor: kBg,
        actions: [
          IconButton(icon: const Icon(Icons.history), onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const CallHistoryScreen())), tooltip: 'Call History'),
          PopupMenuButton<String>(
            color: kCard,
            onSelected: (v) async {
              if (v == 'change_password') {
                Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ChangePasswordScreen()));
              } else if (v == 'dark_mode') {
                final prefs = await SharedPreferences.getInstance();
                setState(() => _darkMode = !_darkMode);
                await prefs.setBool('dark_mode', _darkMode);
              } else if (v == 'logout') {
                _logout();
              }
            },
            itemBuilder: (_) => [
              PopupMenuItem(value: 'change_password', child: const Text('Change Password', style: TextStyle(color: Colors.white))),
              PopupMenuItem(value: 'dark_mode', child: Text(_darkMode ? '☀️ Light Mode' : '🌙 Dark Mode', style: const TextStyle(color: Colors.white))),
              PopupMenuItem(value: 'logout', child: const Text('Logout', style: TextStyle(color: kRed))),
            ],
          ),
        ],
      ),
      body: Column(
        children: [
          // Offline banner
          if (!_online)
            Container(
              width: double.infinity,
              color: kRed,
              padding: const EdgeInsets.symmetric(vertical: 6, horizontal: 16),
              child: const Row(children: [
                Icon(Icons.wifi_off, color: Colors.white, size: 16),
                SizedBox(width: 8),
                Text('No internet connection', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
              ]),
            ),
          Expanded(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(20),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  // Greeting
                  if (_userName.isNotEmpty)
                    Text('Hi, $_userName 👋', style: const TextStyle(fontSize: 22, fontWeight: FontWeight.bold, color: Colors.white)),
                  const SizedBox(height: 4),
                  Text('Language: ${kLanguageLabels[_myLanguage] ?? _myLanguage}', style: const TextStyle(color: Colors.white60)),
                  const SizedBox(height: 28),

                  // Call card
                  Card(
                    color: kCard,
                    child: Padding(
                      padding: const EdgeInsets.all(20),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text('Make a Call', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: Colors.white)),
                          const SizedBox(height: 4),
                          const Text('Both users must have LangCall installed', style: TextStyle(color: Colors.white54, fontSize: 12)),
                          const SizedBox(height: 16),
                          TextField(
                            controller: _phoneCtrl,
                            keyboardType: TextInputType.phone,
                            style: const TextStyle(color: Colors.white),
                            decoration: InputDecoration(
                              labelText: 'Phone number (with country code)',
                              labelStyle: const TextStyle(color: Colors.white54),
                              prefixIcon: const Icon(Icons.phone, color: Colors.white38),
                              filled: true, fillColor: const Color(0xFF0F3460),
                              border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
                              focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: kPrimary)),
                            ),
                          ),
                          const SizedBox(height: 16),
                          // Language selector for my language
                          DropdownButtonFormField<String>(
                            // keyed so it re-reads initialValue once the saved language loads
                            key: ValueKey(_myLanguage),
                            initialValue: _myLanguage,
                            dropdownColor: kCard,
                            style: const TextStyle(color: Colors.white),
                            decoration: InputDecoration(
                              labelText: 'I speak',
                              labelStyle: const TextStyle(color: Colors.white54),
                              filled: true, fillColor: const Color(0xFF0F3460),
                              border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
                            ),
                            items: languageMenuItems(),
                            onChanged: (v) { if (v != null) setState(() => _myLanguage = v); },
                          ),
                          const SizedBox(height: 16),
                          ElevatedButton.icon(
                            onPressed: (_checking || !_online) ? null : _makeCall,
                            icon: _checking
                                ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                                : const Icon(Icons.call),
                            label: const Text('Call'),
                            style: ElevatedButton.styleFrom(backgroundColor: kGreen),
                          ),
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(height: 20),

                  // History shortcut
                  Card(
                    color: kCard,
                    child: ListTile(
                      leading: const Icon(Icons.history, color: kPrimaryLight),
                      title: const Text('Call History', style: TextStyle(color: Colors.white)),
                      subtitle: const Text('View past calls and transcripts', style: TextStyle(color: Colors.white54)),
                      trailing: const Icon(Icons.chevron_right, color: Colors.white38),
                      onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const CallHistoryScreen())),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  @override
  void dispose() {
    _connSub?.cancel();
    _pollTimer?.cancel();
    _phoneCtrl.dispose();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }
}
