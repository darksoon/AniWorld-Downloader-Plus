<p align="center">
  <img src=".github/assets/plus/hero.png" alt="AniWorld-Downloader Plus – Keep every season complete." width="100%">
</p>

# AniWorld-Downloader Plus (Deutsch)

Du hast Anime und Serien auf deinem Server, und irgendwo hört eine Staffel bei
Folge 9 auf, eine Datei hat keinen Ton, und die deutsche Synchro ist längst da,
aber nie geladen worden. **Plus findet das und schließt die Lücken.**

Plus ist ein selbst gehosteter Download-Manager für Anime, Serien und Filme von
AniWorld, SerienStream und weiteren Seiten. Er gleicht jeden Titelordner auf der
Platte mit den Folgenlisten online ab, zeigt, was fehlt, prüft die Dateien auf
Schäden und arbeitet die Lücken in einer übersichtlichen Warteschlange ab.

Plus ist ein Fork von [AniWorld-Downloader](https://github.com/phoenixthrush/AniWorld-Downloader)
und übernimmt dessen Downloader, Seiten-Unterstützung und CLI. Alles Weitere
kommt obendrauf. Was auch ins Original passt, geht dort als Pull Request hin.

> 📖 **[Wiki: Installation, Einrichtung, alle Seiten, CLI und alle Einstellungen](https://github.com/darksoon/AniWorld-Downloader-Plus/wiki/Startseite)** – mit Screenshots.

## Was Plus dazu bringt

- **Vollständigkeits-Check:** jede Serie gegen AniWorld bzw. SerienStream, Folge
  für Folge. Folgen, deren Synchro noch fehlt, zählen als „kommt noch“, nicht als
  Lücke. Specials getrennt, einzelne Folgen dauerhaft ignorierbar, Zuordnung von
  Hand, Doppelfolgen (`S01E01E02`) werden erkannt.
- **Seite pro Titel:** Ring für die Vollständigkeit, Folgenleiste pro Staffel,
  fehlende Folgen zum Anhaken und Laden, Dateizustand.
- **Datei-Prüfung:** unlesbare, stumme, abgeschnittene und doppelte Dateien.
  Kaputte Dateien werden neu geladen; die alte wird erst gelöscht, wenn die neue
  sauber und mindestens so lang ist.
- **Warteschlange:** gruppiert nach „lädt“, „wartet“, „braucht dich“, „fertig“.
  Fehler mit Ursache und nächstem Schritt, Captcha-Folgen werden geparkt statt
  abgebrochen, Pause, Zeitfenster („nur nachts“), automatische Pause bei
  Drosselung, keine doppelten Aufträge, Platzprüfung vor jeder Folge.
- **Verlauf und Statistik:** jede Folge mit Hoster, Sprache, Größe und Tempo,
  Tage-Diagramm, Erfolgsquote pro Hoster.
- **Optional Telegram:** Push, wenn ein Download auf ein Captcha wartet, mit
  Direktlink zum Lösen.
- **Startseite:** eine Suche für alle Seiten, darunter deine Titel mit neuen
  Folgen – ein Klick lädt sie.
- **Auto-Sync:** eine Wolke pro Serie entscheidet, was von selbst nachgeladen
  wird. Vorher ansehen, was der nächste Lauf einreihen würde.
- **Einstellungen:** in Reitern, sofort gespeichert, Download-Zeitfenster mit
  24-Stunden-Balken.
- **Benachrichtigungen:** fertige Downloads, Captcha, Drosselung, knapper
  Speicher – in der Glocke und auf Wunsch per Telegram.
- **Am Handy:** eigene Navigationsleiste unten, nichts scrollt seitlich, lässt
  sich als App auf den Startbildschirm legen.
- Oberfläche auf Deutsch und Englisch.

<p align="center"><img src=".github/assets/plus/home.png" alt="Startseite" width="80%"></p>

## Im Terminal

Dieselben Funktionen auf der Kommandozeile (`aniworldplus queue`, `library missing`, `history stats`, `doctor` …),
sie sprechen mit der laufenden Weboberfläche. Mit `--json` für Skripte.

<p align="center"><img src=".github/assets/plus/cli-queue.png" alt="aniworldplus queue" width="80%"></p>

## Schnellstart

Mit **Python 3.11 oder neuer**:

```bash
python -m pip install -U "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
aniworldplus -w
```

Dann [localhost:8080](http://localhost:8080) öffnen. Plus installiert sich als
Paket `aniworld-plus` mit dem Befehl `aniworldplus` (oder `aniworld-plus`) und
kommt dem Original-Befehl `aniworld` nicht in die Quere. Beide nebeneinander
geht in getrennten Umgebungen, z. B. mit
`pipx install "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"`
(beide nutzen das Python-Modul `aniworld`, also nicht im selben venv).
Einstellungen in `~/.aniworld` bleiben erhalten. Wer von Plus 5.11 oder älter
kommt: erst `pip uninstall aniworld`, dann neu installieren. Docker, CLI und alle
Einstellungen: siehe das [englische README](README.md).

## Lizenz

GPL-3.0-or-later. Enthält Code aus AniWorld-Downloader (MIT) und UI-Teile nach
MediaForge (GPL-3.0-or-later), Details in [`NOTICE.md`](NOTICE.md).
