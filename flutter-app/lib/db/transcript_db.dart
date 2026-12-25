import 'package:path/path.dart';
import 'package:sqflite/sqflite.dart';

class TranscriptEntry {
  final int? id;
  final String roomId, otherPersonName, originalText, translatedText, speakerSlot;
  final int timestampMs;

  const TranscriptEntry({
    this.id,
    required this.roomId,
    required this.otherPersonName,
    required this.originalText,
    required this.translatedText,
    required this.speakerSlot,
    required this.timestampMs,
  });

  Map<String, dynamic> toMap() => {
    if (id != null) 'id': id,
    'roomId': roomId,
    'otherPersonName': otherPersonName,
    'originalText': originalText,
    'translatedText': translatedText,
    'speakerSlot': speakerSlot,
    'timestampMs': timestampMs,
  };

  factory TranscriptEntry.fromMap(Map<String, dynamic> m) => TranscriptEntry(
    id: m['id'],
    roomId: m['roomId'],
    otherPersonName: m['otherPersonName'],
    originalText: m['originalText'],
    translatedText: m['translatedText'],
    speakerSlot: m['speakerSlot'],
    timestampMs: m['timestampMs'],
  );
}

class RoomSummary {
  final String roomId, otherPersonName;
  final int lastMs;
  const RoomSummary({required this.roomId, required this.otherPersonName, required this.lastMs});
}

class TranscriptDb {
  static Database? _db;

  static Future<Database> get db async {
    _db ??= await openDatabase(
      join(await getDatabasesPath(), 'langcall_local.db'),
      version: 1,
      onCreate: (db, _) => db.execute('''
        CREATE TABLE transcripts (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          roomId TEXT NOT NULL,
          otherPersonName TEXT NOT NULL,
          originalText TEXT NOT NULL,
          translatedText TEXT NOT NULL,
          speakerSlot TEXT NOT NULL,
          timestampMs INTEGER NOT NULL
        )
      '''),
    );
    return _db!;
  }

  static Future<void> insert(TranscriptEntry entry) async {
    final d = await db;
    await d.insert('transcripts', entry.toMap(), conflictAlgorithm: ConflictAlgorithm.replace);
  }

  static Future<List<TranscriptEntry>> getByRoom(String roomId) async {
    final d = await db;
    final maps = await d.query('transcripts', where: 'roomId = ?', whereArgs: [roomId], orderBy: 'timestampMs ASC');
    return maps.map(TranscriptEntry.fromMap).toList();
  }

  static Future<List<RoomSummary>> getRoomSummaries() async {
    final d = await db;
    final maps = await d.rawQuery(
      'SELECT roomId, otherPersonName, MAX(timestampMs) as lastMs FROM transcripts GROUP BY roomId ORDER BY lastMs DESC',
    );
    return maps.map((m) => RoomSummary(
      roomId: m['roomId'] as String,
      otherPersonName: m['otherPersonName'] as String,
      lastMs: m['lastMs'] as int,
    )).toList();
  }

  static Future<void> deleteRoom(String roomId) async {
    final d = await db;
    await d.delete('transcripts', where: 'roomId = ?', whereArgs: [roomId]);
  }
}
