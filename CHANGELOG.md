# Änderungen

Was sich in AniWorld-Downloader Plus geändert hat. Der Abschnitt einer Version steht auch auf ihrer Release-Seite.

## 5.16.0

**Neu**
- Bessere Fassungen werden schneller gefunden: Plus liest die Listen der neuesten Uploads von Moflix und MegaKino. Steht dort ein Film, für den du auf eine bessere Fassung wartest, wird er beim nächsten Lauf geprüft (alle 6 Stunden) statt erst nach bis zu einer Woche.
- Die Vollständigkeitsprüfung läuft einmal pro Woche von selbst, möglichst nachts. Voraussetzung ist, dass du sie schon einmal von Hand gestartet hast. Mit `ANIWORLD_COMPLETENESS_DAYS` änderst du den Abstand, `0` schaltet es ab.
- Jede Version hat ab jetzt Release-Notes ([#23](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/23)).

**Behoben**
- Wurde die Vollständigkeitsprüfung gestartet, während gerade ein einzelner Titel geprüft wurde, zeigte die Bibliothek dauerhaft eine laufende Prüfung an.

## 5.15.2

**Behoben**
- Beim Tausch gegen eine bessere Fassung bleibt der alte Film abspielbar, bis der neue Download wirklich beginnt.
- Ein älterer, fehlgeschlagener Tausch lässt sich gefahrlos wiederholen und legt keine zweite Kopie mehr an.
- Lehnt ein Server Anfragen ab, wird sofort der nächste genommen.
- Ignorierte Folgen bleiben auch bei Auto-Sync über den Kalender ignoriert.
- MegaKino: Staffeln überschreiben sich nicht mehr, wenn die Namensvorlage keine Staffel enthält (von Yezun-hikari).
- Die Verlaufsseite ist am PC nicht mehr zu breit.

## 5.15.1

**Behoben** (gefunden von Yezun-hikari)
- Die Vollständigkeitsprüfung bleibt unter dem Suchlimit der Seiten und macht eine Pause, wenn die Suche mehrmals scheitert.
- Ein Ordnername aus nur einem Wort passt nicht mehr mitten in einen fremden Titel.
- Eine Serienseite ohne Folgen gilt als Fehler und nicht mehr als vollständig.

## 5.15.0

**Neu**
- Filmreihen: Die Bibliothek zeigt, welche Teile einer Reihe dir fehlen.
- Filme werden über die IMDb-Nummer zugeordnet, wenn die Seite sie nennt.

## 5.14.0

**Neu**
- Kalender mit den kommenden Folgen von AniWorld und SerienStream, deine Serien sind markiert.
- Auto-Sync lädt auch neue Folgen, die in den Kalendern stehen.
- Nachricht, sobald eine deutsche Synchro einen Termin hat.
- Schnellere Downloads von MegaKino und der Hoster Uqload für Moflix.

## 5.13.0

**Neu** (größtenteils von Yezun-hikari)
- Serien von FilmPalast und MegaKino werden als Serie mit der richtigen Staffel gespeichert.
- FilmPalast auf Englisch, Untertitel-Fassungen bei BurningSeries, Sprache und Genres bei Kinox.
- Weitere Adresse für den Hoster Gupload.

## 5.12.x

Die wichtigsten Neuerungen der vielen kleinen Versionen 5.12.0 bis 5.12.42:

- Bessere Fassungen: Kinoaufnahmen, defekte Dateien und Filme unter 1080p werden erkannt und lassen sich gegen eine gemessene, bessere Fassung tauschen.
- Anmeldung, Benutzer und Anfragen (auch mit Jellyfin-Konto), in den Einstellungen schaltbar.
- Bibliothek: kombinierbare Filter, Auto-Sync direkt am Poster schalten, einzelne Titel neu prüfen, Zuordnung von Hand.
- Scheitern alle Hoster, wird auf die Schwesterseite ausgewichen (AniWorld und SerienStream).
- Optionaler Zwischenordner für laufende Downloads.
