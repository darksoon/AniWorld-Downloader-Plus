# Rundgang Weboberfläche

[← Einrichtung](02-first-setup.md) · **English:** [Web UI tour](../en/03-web-ui.md)

## Startseite

<img src="../images/de/home.webp" width="820">

- **Suche** auf der Seite, die du unter dem Feld auswählst (AniWorld, SerienStream, MegaKino, FilmPalast, Filmo, Mediathek …). **Zufall** schlägt einen Titel vor.
- Die **Statuszeile** unter der Suche zeigt die Warteschlange (wartend, braucht einen Blick), ob Downloads pausiert sind und wie viel Platz frei ist. Ein Tipp darauf öffnet die Warteschlange.
- **Deine Bibliothek** zeigt Titel, die du schon hast, mit Hinweis, wenn online neue Folgen da sind.
- Weiter unten: Neu diese Woche, Genres und Reihen pro Seite.
- In **Neue Animes** tragen Titel ohne Folgen das Zeichen **Angekündigt** oder ihren Starttermin (**Ab 10. Jan.**). Sie stehen hinter den Titeln, die schon da sind.

### Mediathek

Unter **Mediathek** findest du Filme, Serien, Dokus und Konzerte von ARD, ZDF, ARTE, KiKA, ORF, SRF und den dritten Programmen, kostenlos und legal. Die Liste stammt von [MediathekViewWeb](https://mediathekviewweb.de), die Dateien kommen direkt vom Sender, meist in Full HD.

- Serien mit nummerierten Folgen erscheinen als eine Serie mit Staffeln, alles andere als einzelner Film.
- Fassungen mit Audiodeskription, Gebärdensprache oder in anderen Sprachen und Trailer lässt die App weg.
- Die Sender nehmen Sendungen nach einer Weile wieder heraus. Dann meldet der Download, dass sie nicht mehr in der Mediathek ist.
- ORF und SRF geben manches nur im eigenen Land frei.

### Internet Archive

Unter **Archive** suchst du in deutschen Videos, die Privatleute auf [archive.org](https://archive.org) hochgeladen haben: Filmklassiker, VHS-Aufnahmen und seltene Serienfolgen. Die Seite ist zunächst aus, einschalten kannst du sie unter **Einstellungen → Seiten**.

- Ein Upload mit einem Video ist ein Film, einer mit mehreren eine Serie. Oft sind es nur einzelne Folgen.
- Niemand prüft die Uploads. Die Suche filtert Pornografie und Extremistisches heraus und zeigt nichts aus den Jahren 1933 bis 1945, erwischt aber nicht alles.
- Ob ein Upload frei genutzt werden darf, musst du selbst prüfen.

### Suchergebnisse

<img src="../images/de/search.webp" width="820">

Ein kleines Zeichen am Poster heißt: Diesen Titel hast du schon in einer Bibliothek.

## Download-Dialog

<img src="../images/de/download-dialog.webp" width="820">

- **Benachrichtigen, sobald es auf Deutsch kommt** – der Stern setzt die Serie auf die [Merkliste](05-autosync-watchlist.md#merkliste).
- **Sprache / Hoster** – was geladen wird und woher. Die Flaggen neben jeder Folge zeigen, in welchen Sprachen es sie online gibt (🇩🇪 Dub, 🇯🇵🇩🇪 Sub, 🇯🇵🇬🇧 Sub).
- **Ziel** – die Bibliothek, in die die Dateien kommen (nur sichtbar, wenn du mehrere hast).
- **Von Auto-Sync ausschließen** – Auto-Sync reiht diese Serie nie von selbst ein.
- **Folgen** – einzelne Folgen, eine ganze Staffel (**Alle**) oder alles (**Alle auswählen**). Folgen, die schon in der Warteschlange stehen, sind markiert und lassen sich nicht doppelt wählen.
- Unter der Liste steht, **wie viel Platz** die Auswahl ungefähr braucht, geschätzt aus deinen bisherigen Downloads. Reicht der Platz nicht, wird die Zeile rot.

## Warteschlange

<img src="../images/de/queue.webp" width="820">

Gruppiert in **Lädt**, **Wartet**, **Braucht einen Blick** und **Fertig**.

- **Pause / Fortsetzen** für die ganze Warteschlange, oder **Jetzt ausführen**, um das Zeitfenster einmal zu übergehen.
- Der **Zeitfenster-Balken** zeigt, wann geladen werden darf.
- Pro Eintrag: Fortschritt, Geschwindigkeit, Hoster, aktuelle Folge. Im Menü: **Erneut versuchen**, **Fehlende nachladen** (nur die fehlgeschlagenen Folgen), **Abbrechen** und **Entfernen**.
- **Braucht einen Blick** sammelt Einträge mit Problemen: ein ausgefallener Hoster, eine fehlende Sprache, ein ungelöstes Captcha.

### Zweite Sprache

Lädst du eine Folge, die du schon hast, in einer anderen Sprache, kommt sie als weitere Tonspur in dieselbe Datei. Beide Fassungen fangen oft nicht gleich an. Die App vergleicht deshalb Musik und Geräusche an acht Stellen und schiebt den neuen Ton passend. Fehlt in einer Fassung eine Szene, bleibt deine Datei, wie sie ist, und die Warteschlange meldet *Tonspur passt nicht zum Bild*.

Dafür braucht es `numpy` (in Docker und `aniworld-plus[all]` enthalten, sonst `aniworld-plus[align]`). Ohne das Paket, oder wenn der Vergleich nichts Eindeutiges ergibt, zählt nur die Länge: höchstens 5 Sekunden Unterschied.

### Captchas

AniWorld und SerienStream verlangen manchmal ein Captcha. Plus öffnet die Seite dann im eigenen Browser und zeigt sie live in der Warteschlange:

1. Klick am Eintrag auf **Captcha lösen**.
2. Lös es im Fenster (Häkchen setzen, Bilder auswählen …) und drück **Fertig**.
3. Der Download läuft von selbst weiter.

**Später (parken)** stellt die Folge zurück, damit der Rest weiterläuft; mit **Lösen** am geparkten Eintrag startet sie wieder. Reagiert niemand innerhalb der Wartezeit, parkt Plus sie selbst. Mit Telegram bekommst du einen Push mit Link, wenn ein Captcha wartet. Ist die Warteschlange offen, kommt keiner. Reagierst du nicht, bleibt es bei einer Meldung, bis du wieder eins löst, längstens sechs Stunden – siehe [Benachrichtigungen](06-notifications-integrations.md#telegram).

Bevor ein Captcha aufgeht, sieht Plus nach, ob eine andere Seite dieselbe Folge ohne Captcha hat: AniWorld und SerienStream vertreten sich gegenseitig, danach kommt Moflix (nur deutsch und nur, wenn eingeschaltet). Die Serie muss dieselbe IMDb-ID haben, die Datei heißt wie sonst auch. Abschalten kannst du das unter **Einstellungen → Downloads**.

**Geparkte Folgen laden in Portionen weiter.** Die Seiten geben nach einer Pause meist einige Folgen ohne Captcha heraus. Ist die Warteschlange leer, holt Plus deshalb einmal pro Stunde, was so kommt, und hört auf, sobald die Seite ein Captcha verlangt. Gibt sie nichts heraus, werden die Abstände länger (bis sechs Stunden). Wann es weitergeht, steht am geparkten Eintrag. Folgen von Auto-Sync und Merkliste parken gleich, ohne dass ein Captcha aufgeht oder eine Meldung kommt. Abschalten kannst du das unter **Einstellungen → Downloads**.

Plus löst Captchas nie selbst.

## Verlauf

<img src="../images/de/history.webp" width="820">

Jede fertige und fehlgeschlagene Folge mit Zeit, Größe, Hoster und Sprache. Oben Statistiken (heute, diese Woche, Erfolgsquote, häufigste Hoster, Speicher). Fehlgeschlagene Zeilen zeigen einen kurzen Grund („Hoster offline“, „Sprache fehlt“, „Video entfernt“ …); ein Klick zeigt die ganze Meldung. Mehrere Versuche derselben Folge werden zu einer Zeile zusammengefasst.

## Glocke

<img src="../images/de/bell.webp" width="820">

Die Glocke sammelt, was passiert ist, während du weg warst: fertige und fehlgeschlagene Downloads, wartende Captchas, abgeschlossene Bibliotheksprüfungen, Treffer der Merkliste, abgelaufene Anmeldungen. Fehlgeschlagene Downloads startest du dort mit **Wiederholen** neu. **Alle als gelesen markieren** leert den Zähler.

## Tastatur

| Taste | Wirkung |
| --- | --- |
| `Strg + K` (`⌘ K`) | Zur Suche springen |
| `Esc` | Dialoge schließen |

## Am Handy

| Start | Merkliste | Bibliothek |
| --- | --- | --- |
| <img src="../images/de/mobile-home.webp" width="250"> | <img src="../images/de/mobile-watchlist.webp" width="250"> | <img src="../images/de/mobile-library.webp" width="250"> |

Die Leiste unten bringt Start, Bibliothek, Warteschlange, Verlauf und Einstellungen unter den Daumen. Über das Browsermenü **Zum Startbildschirm hinzufügen** installierst du Plus als App mit eigenem Symbol.

Von unterwegs erreichst du Plus über ein VPN (WireGuard, Tailscale, NetBird …) oder einen Reverse Proxy mit Anmeldung – siehe [Probleme & FAQ](09-troubleshooting.md#reverse-proxy-und-andere-hostnamen).

Weiter: **[Bibliothek & Vollständigkeit →](04-library.md)**
