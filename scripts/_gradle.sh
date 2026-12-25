# Sourced by the build scripts, from inside android-app/: sets GRADLE to a Gradle that can build it.
if [ -f gradle/wrapper/gradle-wrapper.jar ]; then
  GRADLE=./gradlew
else
  # gradle-wrapper.jar is missing from the repo: use the Gradle that Android Studio downloaded
  _GRADLE_VERSION="$(sed -n 's/.*gradle-\([0-9.]*\)-bin\.zip.*/\1/p' gradle/wrapper/gradle-wrapper.properties)"
  GRADLE="$(ls -d "$HOME"/.gradle/wrapper/dists/gradle-"$_GRADLE_VERSION"-bin/*/gradle-"$_GRADLE_VERSION"/bin/gradle 2>/dev/null | head -1)"
  [ -n "$GRADLE" ] || { echo "❌ Gradle $_GRADLE_VERSION not found. Open android-app in Android Studio once, then re-run." >&2; exit 1; }
fi
