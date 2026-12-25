import 'package:flutter/material.dart';
import '../constants.dart';
import '../models/auth_models.dart';
import '../services/api_service.dart';
import '../services/session_manager.dart';
import '../theme/app_theme.dart';

class CallHistoryScreen extends StatefulWidget {
  const CallHistoryScreen({super.key});
  @override
  State<CallHistoryScreen> createState() => _CallHistoryScreenState();
}

class _CallHistoryScreenState extends State<CallHistoryScreen> {
  final _session = SessionManager();
  late final ApiService _api = ApiService(_session);

  List<CallHistoryItem> _items = [];
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    try {
      final items = await _api.getCallHistory();
      if (mounted) setState(() { _items = items; _loading = false; });
    } catch (_) {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _blockUser(CallHistoryItem item, int index) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        backgroundColor: kCard,
        title: Text('Block ${item.otherName}?', style: const TextStyle(color: Colors.white)),
        content: Text('${item.otherName} will no longer be able to call you.', style: const TextStyle(color: Colors.white70)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          TextButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Block', style: TextStyle(color: kRed)),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    try {
      await _api.blockUser(item.otherName);
      setState(() => _items.removeAt(index));
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('${item.otherName} blocked')));
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Could not block user')));
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: kBg,
      appBar: AppBar(title: const Text('Call History'), backgroundColor: kBg),
      body: _loading
          ? const Center(child: CircularProgressIndicator(color: kPrimary))
          : _items.isEmpty
              ? const Center(child: Column(mainAxisSize: MainAxisSize.min, children: [
                  Text('📞', style: TextStyle(fontSize: 48)),
                  SizedBox(height: 12),
                  Text('No calls yet', style: TextStyle(color: Colors.white60, fontSize: 16)),
                ]))
              : ListView.builder(
                  padding: const EdgeInsets.all(16),
                  itemCount: _items.length,
                  itemBuilder: (_, i) {
                    final item = _items[i];
                    return _HistoryCard(
                      item: item,
                      onBlock: () => _blockUser(item, i),
                    );
                  },
                ),
    );
  }
}

class _HistoryCard extends StatelessWidget {
  final CallHistoryItem item;
  final VoidCallback onBlock;
  const _HistoryCard({required this.item, required this.onBlock});

  String _duration(int s) {
    if (s == 0) return '—';
    return '${(s ~/ 60).toString().padLeft(2, '0')}:${(s % 60).toString().padLeft(2, '0')}';
  }

  String _date(String iso) {
    try {
      final t = iso.split('T');
      return '${t[0]}  ${t[1].substring(0, 5)}';
    } catch (_) { return iso; }
  }

  @override
  Widget build(BuildContext context) {
    final missed = item.isMissed;
    return Card(
      color: kCard,
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        child: Row(
          children: [
            // Icon
            Text(missed ? '📵' : item.direction == 'outgoing' ? '📤' : '📥',
              style: const TextStyle(fontSize: 22)),
            const SizedBox(width: 12),
            // Info
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(item.otherName, style: TextStyle(
                    color: missed ? kRed : Colors.white,
                    fontWeight: FontWeight.bold, fontSize: 15)),
                  const SizedBox(height: 2),
                  Text(
                    '${item.myLanguage.capitalized} ↔ '
                    '${item.otherLanguage.capitalized}',
                    style: const TextStyle(color: Colors.white54, fontSize: 12)),
                  const SizedBox(height: 2),
                  Text(_date(item.startedAt), style: const TextStyle(color: Colors.white38, fontSize: 11)),
                ],
              ),
            ),
            // Duration + Block
            Column(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Text(missed ? 'Missed' : _duration(item.durationSeconds),
                  style: TextStyle(color: missed ? kRed : kGreen, fontWeight: FontWeight.bold, fontSize: 13)),
                const SizedBox(height: 6),
                GestureDetector(
                  onTap: onBlock,
                  child: const Text('🚫 Block', style: TextStyle(color: kRed, fontSize: 11)),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
