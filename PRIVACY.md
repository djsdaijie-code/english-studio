# 拾句 Privacy

Chinese-to-English practice stores submitted answers, hints, dates and retry selections locally. Enter compares the answer on this device. Selecting AI comparison sends the prompt, reference sentence and your answer to DeepSeek. Selecting playback of your own answer can send that answer to the configured speech service.

拾句 (formerly English Studio) stores articles, progress, practice history, translations, audio caches and FSRS data locally. The Windows data directory remains `%LOCALAPPDATA%\EnglishStudio`; the macOS directory is `~/Library/Application Support/EnglishStudio/`. Windows legacy data is copied only when the current directory has no database, and the legacy directory is retained.

DeepSeek, MiniMax and Free Dictionary are optional online services. Configured translation, proofreading, vocabulary and AI read-aloud features send the necessary text to their provider. Cached content can be reused offline.

In course shadowing, the microphone starts only when you press the record button or R in speaking mode. Press Space to save or Esc to discard. The first and latest successful takes are stored as local WAV files under `shadowing` in the data directory. They include the date and take number. No recording is uploaded or sent for scoring. Confirm deletion through the lock button to remove the first take. Clearing the speech cache leaves recordings intact. Database-only backups exclude these files.

The floating dictionary stores window geometry and up to 12 recent word or phrase searches in `dictionary.ini` in the local data directory. Click the empty search box to clear recent searches. This leaves study records and cached translations intact. Double-clicking an English word or choosing a previous search submits a lookup. Long-text translation and speech can send multiple sentence requests when content is uncached.

Keys are stored in Windows Credential Manager or the native macOS Keychain, not in SQLite, ordinary settings, logs or source control. Builds contain no user credentials or databases. Removing the application leaves user data and credentials in place. Back up the full data directory while the application is closed so that SQLite WAL/SHM files are included when present. Credentials must be configured again when moving to another operating system.
