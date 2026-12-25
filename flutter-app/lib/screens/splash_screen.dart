import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../services/session_manager.dart';
import 'onboarding_screen.dart';
import 'login_screen.dart';
import 'home_screen.dart';

class SplashScreen extends StatefulWidget {
  const SplashScreen({super.key});
  @override
  State<SplashScreen> createState() => _SplashScreenState();
}

class _SplashScreenState extends State<SplashScreen> {
  @override
  void initState() {
    super.initState();
    _navigate();
  }

  Future<void> _navigate() async {
    final prefs = await SharedPreferences.getInstance();
    final onboardingDone = prefs.getBool('onboarding_done') ?? false;
    final session = SessionManager();
    final loggedIn = await session.isLoggedIn;

    if (!mounted) return;

    Widget target;
    if (!onboardingDone) {
      target = const OnboardingScreen();
    } else if (loggedIn) {
      target = const HomeScreen();
    } else {
      target = const LoginScreen();
    }

    Navigator.of(context).pushReplacement(
      MaterialPageRoute(builder: (_) => target),
    );
  }

  @override
  Widget build(BuildContext context) {
    return const Scaffold(
      backgroundColor: Color(0xFF1A1A2E),
      body: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text('🌏', style: TextStyle(fontSize: 64)),
            SizedBox(height: 16),
            Text('LangCall', style: TextStyle(fontSize: 32, fontWeight: FontWeight.bold, color: Colors.white)),
            SizedBox(height: 8),
            Text('Breaking Language Barriers', style: TextStyle(color: Colors.white54)),
            SizedBox(height: 40),
            CircularProgressIndicator(color: Color(0xFF6200EE)),
          ],
        ),
      ),
    );
  }
}
