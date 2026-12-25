import 'package:flutter/material.dart';

const kBg = Color(0xFF1A1A2E);
const kCard = Color(0xFF16213E);
const kPrimary = Color(0xFF6200EE);
const kPrimaryLight = Color(0xFFBB86FC);
const kGreen = Color(0xFF4CAF50);
const kRed = Color(0xFFF44336);

ThemeData buildTheme(bool dark) => ThemeData(
  brightness: dark ? Brightness.dark : Brightness.light,
  scaffoldBackgroundColor: dark ? kBg : const Color(0xFFF5F5F5),
  colorScheme: ColorScheme.fromSeed(
    seedColor: kPrimary,
    brightness: dark ? Brightness.dark : Brightness.light,
    surface: dark ? kCard : Colors.white,
  ),
  useMaterial3: true,
  inputDecorationTheme: InputDecorationTheme(
    border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
    filled: true,
    fillColor: dark ? kCard : Colors.white,
  ),
  elevatedButtonTheme: ElevatedButtonThemeData(
    style: ElevatedButton.styleFrom(
      backgroundColor: kPrimary,
      foregroundColor: Colors.white,
      minimumSize: const Size(double.infinity, 52),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      textStyle: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
    ),
  ),
  cardTheme: CardThemeData(
    color: dark ? kCard : Colors.white,
    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
    elevation: 4,
  ),
  appBarTheme: AppBarTheme(
    backgroundColor: dark ? kBg : kPrimary,
    foregroundColor: Colors.white,
    elevation: 0,
  ),
);
