# Änderungen / Changelog

Was sich in AniWorld-Downloader Plus geändert hat. Der Abschnitt einer Version steht auch auf ihrer Release-Seite.

What changed in AniWorld-Downloader Plus. The section of a version is also shown on its release page.

## 5.33.0

### 🇩🇪 Deutsch

**Neu**

- **Geparkte Folgen laden von selbst weiter, in Portionen.** Die Seiten geben nach einer Pause meist einige Folgen ohne Captcha heraus. Ist die Warteschlange leer, holt Plus einmal pro Stunde, was so kommt, und hört auf, sobald die Seite ein Captcha verlangt. Am geparkten Eintrag steht, wann es weitergeht. Abschaltbar unter Einstellungen → Downloads.
- **Weniger Captcha-Meldungen:** Folgen von Auto-Sync und Merkliste parken gleich und laufen in Portionen, statt nachts ein Captcha zu öffnen, das niemand löst.
- **Die Glocke sagt Benutzern, was aus ihrer Anfrage wurde:** freigegeben oder abgelehnt, mit Grund.

**Behoben**

- „Gespeicherter Login wirkt nicht mehr“ kommt nicht mehr, wenn der Login nur gerade keine weiteren Folgen hergibt.
- Kinox: Eine Fassung in der falschen Sprache wird nicht mehr als die gewünschte gespeichert.
- Ein Direktdownload, der mitten in der Datei abreißt, gilt als gescheitert statt als fertig.
- Dateien mit einstelligen Nummern wie `S1E5` werden in der Bibliothek erkannt.
- Merkliste: Scheiternde Folgen mit Untertiteln werden nicht mehr alle vier Stunden neu eingereiht.
- Discord: Zweimal gewünschte Folgen werden nicht doppelt geladen.
- Auto-Sync sieht eine übersprungene Lücke am nächsten Tag wieder an, nicht erst nach einer Woche.
- Der Zeitplan versteht „alle 6 Stunden“ und „alle 30 Minuten“.
- Läuft die Anmeldung ab, während eine Seite offen ist, führt sie zur Anmeldung, statt still alte Daten zu zeigen.
- Dialoge: Tab bleibt im Fenster, Escape schließt nur das oberste.

**Sicherheit**

- Einen Titel zu löschen kann nicht mehr mit einer Reparatur oder einem Tausch derselben Datei zusammentreffen.
- Eine beschädigte Schlüsseldatei für die Anmeldung wird ersetzt statt benutzt. Setzt ein Admin ein neues Passwort, endet die Anmeldung auf anderen Geräten sofort.
- Das systemd-Beispiel in der Anleitung startet mit Anmeldung.

### 🇬🇧 English

**New**

- **Parked episodes go on by themselves, in portions.** After a break the sites usually hand out some episodes without a captcha. While the queue is empty, Plus fetches what comes that way once an hour and stops as soon as the site asks for a captcha. The parked entry says when it goes on. It can be switched off under Settings → Downloads.
- **Fewer captcha messages:** episodes from Auto-Sync and the watchlist park at once and load in portions, instead of opening a captcha at night that nobody solves.
- **The bell tells users what became of their request:** approved or declined, with the reason.

**Fixed**

- "Saved login no longer works" no longer appears when the login just gives no further episodes for now.
- Kinox: a version in the wrong language is no longer saved as the one you asked for.
- A direct download that breaks off in the middle of the file counts as failed instead of finished.
- Files with one-digit numbers such as `S1E5` are recognised in the library.
- Watchlist: failing episodes with subtitles are no longer queued again every four hours.
- Discord: episodes asked for twice are not loaded twice.
- Auto-Sync looks at a skipped gap again the next day instead of after a week.
- The schedule understands the German "alle 6 Stunden" and "alle 30 Minuten".
- When the sign-in runs out while a page is open, it leads to the sign-in instead of quietly showing old data.
- Dialogs: Tab stays inside the window, Escape closes only the top one.

**Security**

- Deleting a title can no longer coincide with a repair or a swap of the same file.
- A damaged key file for the sign-ins is replaced instead of used. When an admin sets a new password, the sign-in on other devices ends at once.
- The systemd example in the guide starts with the sign-in switched on.

## 5.32.2

### 🇩🇪 Deutsch

**Behoben**

- Auto-Sync reiht keine Folgen mehr ein, die s.to nur angekündigt hat oder als leeren Platzhalter führt. Bisher landeten sie beim Auffüllen von Lücken in der Warteschlange und scheiterten mit „No provider data found for language“. Sobald eine Folge in deiner Sprache erscheint, wird sie wie gewohnt geladen.

### 🇬🇧 English

**Fixed**

- Auto-Sync no longer queues episodes s.to has only announced or lists as an empty placeholder. Until now, filling gaps put them in the queue, where they failed with "No provider data found for language". Once an episode is out in your language, it is loaded as usual.

## 5.32.1

### 🇩🇪 Deutsch

**Behoben**

- Das Docker-Image lässt sich wieder bauen. Für 5.32.0 gab es keins, weil dem Browser-Paket eine Systembibliothek fehlte. Alle Neuerungen von 5.32.0 sind enthalten.

### 🇬🇧 English

**Fixed**

- The Docker image builds again. There was none for 5.32.0 because the browser package was missing a system library. Everything new in 5.32.0 is included.

## 5.32.0

### 🇩🇪 Deutsch

**Neu**

- **Gescheiterte Downloads laufen von selbst noch einmal**, nach 3, 6 und 12 Stunden. Das gilt nur, wenn Warten helfen kann, zum Beispiel bei einem Hoster in Wartung. Abschaltbar unter Einstellungen → Downloads.
- **Volles Laufwerk: Die Warteschlange wartet**, statt einen Auftrag nach dem anderen scheitern zu lassen. Sobald wieder Platz ist, geht es weiter.
- **Neue Karte „Bessere Versionen“ in den Einstellungen.** Was Plus von selbst sucht und tauscht, lässt sich jetzt dort schalten. Neu und zunächst aus: auch bessere Fassungen für Filme der Bibliothek und gefundene Synchros ohne Klick tauschen.

**Behoben**

- BurningSeries: In Staffeln mit gemischten Sprachen fehlten Folgen, die es nur in einer der Sprachen gibt. Jetzt stehen alle in der Liste, jede mit ihren Sprachen (nach Yezun-hikari und phoenixthrush).
- MegaKino: Ist die Seite kurz nicht erreichbar, wird eine Serie nicht mehr als Film angeboten.
- FilmPalast: Zwei gleichnamige Filme aus demselben Jahr werden nicht mehr zusammengelegt, wenn die Regie verschieden ist.
- AniWorld-Suche ohne doppelte Treffer, Kinox-Treffer mit leerer Überschrift behalten ihren Titel.
- „Sofort abbrechen“ wirkt auch, während ffmpeg eine Datei nur umpackt. Ein Download, der nur noch Warnungen ausgibt, hängt nicht mehr ohne Ende.
- Die Merkliste versucht eine Folge, die immer wieder scheitert, nicht mehr alle vier Stunden.
- Gelöschte oder herabgestufte Konten verlieren ihre Rechte sofort statt nach bis zu einer Minute.
- Poster aus dem Netz werden nur noch von öffentlichen Adressen geladen.

### 🇬🇧 English

**New**

- **Failed downloads are tried again on their own**, after 3, 6 and 12 hours. Only when waiting can help, for example with a hoster in maintenance. It can be switched off under Settings → Downloads.
- **Full disk: the queue waits** instead of failing one item after the other. It goes on once there is room.
- **New card "Better versions" in the settings.** What Plus looks for and swaps on its own can be switched there now. New and off at first: also swap better copies of library films and found dubs without a click.

**Fixed**

- BurningSeries: seasons with mixed languages were missing episodes that exist in only one of them. All are listed now, each with its languages (after Yezun-hikari and phoenixthrush).
- MegaKino: a series is no longer offered as a film when the site cannot be reached for a moment.
- FilmPalast: two films of the same name and year are no longer merged when their directors differ.
- AniWorld search without double hits, Kinox hits with an empty heading keep their title.
- "Cancel now" also works while ffmpeg only repacks a file. A download that prints nothing but warnings no longer hangs forever.
- The watch list no longer tries an episode that keeps failing every four hours.
- Deleted or demoted accounts lose their rights at once instead of after up to a minute.
- Online posters are only loaded from public addresses.

## 5.31.0

### 🇩🇪 Deutsch

**Neu**

- **Plus erkennt Serien auch unter anderem Ordnernamen als vorhanden.** Auf den Suchseiten und beim Laden gilt jetzt, was der Vollständigkeits-Check oder du selbst zugeordnet haben, zum Beispiel „Kono Suba“ oder „Pet Girl“. Abweichende Satzzeichen („Frieren - Beyond“ statt „Frieren: Beyond“) stören nicht mehr.
- **Keine doppelten Folgen mehr.** Liegt eine Folge auf Deutsch oder Englisch synchronisiert schon unter anderem Dateinamen im Ordner der Serie, wird sie nicht noch einmal geladen.

**Behoben**

- Hat eine Folge auf der Seite keinen Hoster, nennt die Warteschlange das als Grund statt „Unbekannter Fehler“.

### 🇬🇧 English

**New**

- **Plus recognises series as present under other folder names.** The search pages and downloads now use what the completeness check or you matched, for example "Kono Suba" or "Pet Girl". Different punctuation ("Frieren - Beyond" instead of "Frieren: Beyond") no longer matters.
- **No more double episodes.** When a German or English dub of an episode is in the series folder under another file name already, it is not loaded again.

**Fixed**

- When an episode has no hoster on the site, the queue names that as the reason instead of "Unknown error".

## 5.30.2

### 🇩🇪 Deutsch

**Behoben**

- Zeigt BurningSeries statt des Players nur Werbung für ein VPN, hört Plus nach drei Folgen auf. Bisher wurde jede Folge der Serie bis zu sechsmal versucht.
- Die Warteschlange nennt den Grund statt „Unbekannter Fehler“: „Die Seite gibt kein Video heraus“ oder „Sprache nicht verfügbar“.

### 🇬🇧 English

**Fixed**

- When BurningSeries shows only an advert for a VPN instead of the player, Plus stops after three episodes. So far every episode of the series was tried up to six times.
- The queue names the reason instead of "Unknown error": "The site hands out no video" or "Language not available".

## 5.30.1

### 🇩🇪 Deutsch

**Sicherheit**

- **Docker: Die Weboberfläche ist nur noch vom selben Rechner aus erreichbar.** Bisher stand sie ohne Anmeldung im ganzen Netz offen. Wer sie im Netz braucht, schaltet die Anmeldung ein und setzt `ANIWORLD_BIND=0.0.0.0` (siehe [Installation](docs/de/01-installation.md)). Läuft Plus ohne Anmeldung offen im Netz, steht jetzt eine Warnung im Protokoll.
- Ein eingespieltes Backup kann keine Platzhalter wie `${...}` mehr in die Einstellungen bringen.
- Der Webhook-Text steht nicht mehr im Export der Einstellungen, er kann einen Schlüssel enthalten.
- Benutzer ohne Adminrechte sehen im Verlauf keine Ordner des Servers mehr.
- Die Protokolldatei kann nur noch der eigene Benutzer lesen.
- Ein neues Konto mit dem Namen eines gelöschten erbt dessen Downloads nicht mehr.

**Behoben**

- Abbrechen wirkt auch in der Pause vor dem zweiten Versuch. Bisher wurde die Folge trotzdem noch geladen.
- Verlangt der Hoster VOE ein Captcha, nimmt Plus erst einen anderen Hoster. Hilft keiner, wird die Folge geparkt. Bisher wurde bis zu dreimal hintereinander gewartet.
- Captcha-Seiten mit Fehlercode werden als Captcha erkannt.
- Ein Klick ins Captcha, während die Seite gerade wechselt, bricht den Download nicht mehr ab.
- Ein Zeitfenster mit gleichem Anfang und Ende hält die Warteschlange nicht mehr an.

**Entfernt**

- Die Addons aus 5.30.0 sind vorerst wieder draußen. Einstellungen wie `ANIWORLD_ADDONS_DIR` haben keine Wirkung mehr.

### 🇬🇧 English

**Security**

- **Docker: the Web UI is only reachable from the same machine now.** So far it was open to the whole network without a login. If you need it there, turn the login on and set `ANIWORLD_BIND=0.0.0.0` (see [Installation](docs/en/01-installation.md)). When Plus runs open to the network without a login, the log now warns about it.
- A restored backup can no longer bring placeholders like `${...}` into the settings.
- The webhook body is no longer part of the settings export, it can hold a token.
- Users without admin rights no longer see folders of the server in the history.
- Only the own user can read the log file.
- A new account with the name of a deleted one no longer inherits its downloads.

**Fixed**

- Cancelling also works in the pause before the second try. So far the episode was still loaded.
- When the hoster VOE asks for a captcha, Plus takes another hoster first. If none helps, the episode is parked. So far it waited up to three times in a row.
- Captcha pages with an error status are recognised as captchas.
- A click into the captcha while the page is changing no longer ends the download.
- A time window with the same start and end no longer stops the queue.

**Removed**

- The addons of 5.30.0 are out again for now. Settings like `ANIWORLD_ADDONS_DIR` no longer do anything.

## 5.30.0

### 🇩🇪 Deutsch

**Neu**

- **Addons:** Du kannst eigene Seiten hinzufügen, ohne Plus zu ändern. Ein Addon ist eine Python-Datei in einem Ordner, den du als `ANIWORLD_ADDONS_DIR` in die `.env` einträgst. Die Seite steht danach auf der Startseite, in der Suche und in den Einstellungen. Ein fehlerhaftes Addon wird übersprungen. Ohne Ordner ist die Funktion aus. Ein Addon darf alles, was Plus darf: Nimm nur Dateien, die du gelesen hast. Die Anleitung mit Beispiel steht unter [Addons](docs/de/11-addons.md).
- **Fertiges crawl4ai-Addon:** Für Seiten, die JavaScript brauchen. Du trägst Suchadresse und Filmadresse in eine JSON-Datei ein, programmieren musst du nichts. Es nutzt deinen eigenen crawl4ai-Dienst (`ANIWORLD_BROWSER_URL`, `ANIWORLD_BROWSER_TOKEN`). Lässt eine Seite den Browser nicht herein, hört das Addon auf.
- **Vorlage zum Selberbauen:** `addons/_template.py` ist ein kommentiertes Grundgerüst in Python. Titel, Jahr, Bild und Hoster liest Plus selbst aus der Filmseite.

### 🇬🇧 English

**New**

- **Addons:** you can add sites of your own without changing Plus. An addon is a Python file in a folder that you put into the `.env` as `ANIWORLD_ADDONS_DIR`. The site then shows up on the home page, in the search and in the settings. A broken addon is skipped. Without a folder the feature is off. An addon can do everything Plus can: only use files you have read. The guide with an example is under [Addons](docs/en/11-addons.md).
- **Ready-made crawl4ai addon:** for sites that need JavaScript. You put the search address and the film address into a JSON file, no programming needed. It uses your own crawl4ai service (`ANIWORLD_BROWSER_URL`, `ANIWORLD_BROWSER_TOKEN`). If a site does not let the browser in, the addon stops.
- **Template for your own:** `addons/_template.py` is a commented skeleton in Python. Plus reads title, year, picture and hosters from the film page itself.

## 5.29.1

### 🇩🇪 Deutsch

**Geändert**

- **MangaFire ist bei neuen Installationen aus.** Die Seite hat ihre Schnittstelle geändert, Suche und Downloads schlagen dort zurzeit fehl. In den Einstellungen steht jetzt ein Hinweis. Wer MangaFire schon eingeschaltet hat, behält die Einstellung und kann es dort selbst ausschalten.

**Behoben**

- Der Hilfetext bei den API-Schlüsseln nannte für den Start mit Anmeldung `-wa`, richtig ist `-wA`.

### 🇬🇧 English

**Changed**

- **MangaFire is off on new installs.** The site changed its interface, so search and downloads fail there for now. The settings say so as well. If you already had MangaFire switched on, your setting stays and you can turn it off there.

**Fixed**

- The API key help text named `-wa` for starting with a login, the correct flag is `-wA`.

## 5.29.0

### 🇩🇪 Deutsch

**Neu**

- **Ausweichen statt Captcha:** Verlangt SerienStream oder AniWorld ein Captcha, sieht Plus erst nach, ob die jeweils andere Seite oder Moflix dieselbe Folge ohne Captcha hat. Die Serie muss dieselbe IMDb-ID haben, bei Moflix muss auch der Folgentitel passen. Die Datei heißt wie sonst auch. Erst wenn keine Seite hilft, öffnet sich das Captcha. Moflix wird nur gefragt, wenn es eingeschaltet ist.

### 🇬🇧 English

**New**

- **Another site instead of a captcha:** when SerienStream or AniWorld asks for a captcha, Plus first checks whether the other one or Moflix has the same episode without one. The series must have the same IMDb ID, on Moflix the episode title has to match as well. The file keeps its usual name. The captcha only opens when no site helps. Moflix is only asked when it is switched on.

## 5.28.2

### 🇩🇪 Deutsch

**Behoben**

- **Falsche Folgennummer:** Steht auf der Seite als englischer Titel nur „Episode 21“, obwohl es die achte Folge der Staffel ist, wurde sie als Folge 21 gespeichert. Die echte Folge 21 ließ sich danach nicht laden („Episode path belongs to a different episode“). Solche Titel zählen nicht mehr, wenn die Nummer schon einer anderen Folge der Staffel gehört.

### 🇬🇧 English

**Fixed**

- **Wrong episode number:** if the site gave only "Episode 21" as the English title of the eighth episode of a season, it was saved as episode 21. The real episode 21 then failed ("Episode path belongs to a different episode"). Such a title no longer counts when the number already belongs to another episode of the season.

## 5.28.1

### 🇩🇪 Deutsch

**Verbessert**

- **Weniger Captcha-Meldungen:** Telegram meldet sich nicht mehr, solange du die Warteschlange offen hast. Reagierst du auf ein Captcha nicht, bleibt es bei einer Meldung, statt bei jeder Serie eine neue zu schicken. Sobald du wieder ein Captcha löst, oder nach sechs Stunden, meldet sich Plus wieder.

### 🇬🇧 English

**Improved**

- **Fewer captcha messages:** Telegram stays silent while you have the queue page open. If you do not react to a captcha, it stays at one message instead of a new one for every series. Messages come back once you solve a captcha again, or after six hours.

## 5.28.0

### 🇩🇪 Deutsch

**Neu**

- **Internet Archive:** Eine weitere Seite mit deutschen Aufnahmen, die Privatleute auf [archive.org](https://archive.org) hochgeladen haben, darunter Filmklassiker und seltene Serienfolgen. Ein Upload mit mehreren Videos erscheint als Serie, die Folgennummern kommen aus den Dateinamen. Einschalten unter **Einstellungen → Seiten**, sie ist zunächst aus.
  - Niemand prüft, was dort hochgeladen wird. Die Suche filtert Pornografie und Extremistisches heraus und zeigt nichts aus den Jahren 1933 bis 1945, erwischt aber nicht alles. Zum Stöbern gibt es nur Filme bis 1932.
  - Ob ein Upload frei genutzt werden darf, musst du selbst prüfen.

### 🇬🇧 English

**New**

- **Internet Archive:** another site, with German recordings private people uploaded to [archive.org](https://archive.org), among them film classics and rare episodes. An upload with several videos appears as a series, the episode numbers come from the file names. Switch it on under **Settings → Sites**, it is off at first.
  - Nobody checks what is uploaded there. The search filters adult and extremist videos and shows nothing from 1933 to 1945, but it cannot catch everything. Browsing is limited to films up to 1932.
  - Whether an upload is free to use is up to you to check.

## 5.27.5

### 🇩🇪 Deutsch

**Verbessert**

- **Neue Animes:** AniWorld führt auch Titel als neu, von denen es noch keine Folge gibt. Sie sind jetzt als „Angekündigt“ gekennzeichnet, mit Starttermin, wenn die Seite einen nennt, und stehen hinter den Titeln, die schon da sind.
- **Download-Dialog:** Bei angekündigten Folgen steht der Termin statt „[Nicht verfügbar]“. Sie lassen sich nicht mehr auswählen, weil es noch nichts zu laden gibt.

### 🇬🇧 English

**Improved**

- **New Animes:** AniWorld also lists titles as new that have no episode yet. They are now marked as “Announced”, with their start date if the site names one, and come after the titles that are already out.
- **Download dialog:** announced episodes show their date instead of “[Not available]”. They can no longer be selected, as there is nothing to download yet.

## 5.27.4

### 🇩🇪 Deutsch

**Verbessert**

- **Bessere Versionen für Filme:** Die Suche probiert jetzt auch den Originaltitel und den Titel ohne Untertitel, wenn der volle Name nichts findet. Andere Schreibweisen (`große`/`grosse`, `ä`/`ae`, kleine Tippfehler der Seite) zählen als derselbe Film, Jahr und Länge müssen weiter passen. Tote Links verbrauchen keinen der drei Versuche pro Seite mehr.
- **Sicherung:** „Doch beim jetzigen Stand bleiben“ nimmt auch Einstellungen und Listen zurück, vorher nur die Datenbank. Neu dabei sind stumme Serien, als „in Ordnung“ markierte Dateien und eigenes CSS samt Shader.

**Behoben**

- **Schon vorhanden:** Bei Serien von MegaKino und FilmPalast zeigt der Download-Dialog, welche Folgen schon da sind. Auf der Startseite bekommt „Titel - 1 Staffel“ den Haken, wenn genau diese Staffel da ist.
- **Wiederherstellen:**
  - Ein Film, der gerade getauscht wird, verschwindet dabei nicht mehr.
  - Schlägt es fehl, etwa weil der Datenträger voll ist, bleibt alles beim Alten.
  - Alle Anmeldungen vor dem Neustart enden, und gelöschte API-Schlüssel bleiben gelöscht.
- **Tägliche Sicherung:** Eine beschädigte Sicherung oder eine mit Datum in der Zukunft hält sie nicht mehr auf.
- **Freie Folgen pro Tag:** Gezählt wird nur, was wirklich in die Warteschlange kommt. Eine offene Anfrage hält Folgen, die noch frei wären, nicht mehr auf.

### 🇬🇧 English

**Improved**

- **Better versions of films:** the search now also tries the original title and the title without its subtitle when the full name finds nothing. Other spellings (`große`/`grosse`, `ä`/`ae`, small typos of the site) count as the same film, year and length still have to fit. Dead links no longer use up one of the three tries per page.
- **Backup:** "Keep the present state" also takes back settings and lists, before it was only the database. Muted series, files marked as fine and custom CSS and shader are now included.

**Fixed**

- **Already there:** for series from MegaKino and FilmPalast the download dialog shows which episodes you have. On the home page "Title - 1 Staffel" gets its tick when exactly that season is there.
- **Restore:**
  - A film that is being swapped no longer disappears.
  - When it fails, for example because the disk is full, everything stays as it was.
  - All sign-ins from before the restart end, and deleted API keys stay deleted.
- **Daily backup:** a damaged backup or one dated in the future no longer stops it.
- **Free episodes per day:** only what really enters the queue counts. An open request no longer holds up episodes that would still be free.

## 5.27.3

Übernommen aus offenen Pull Requests von Yezun-hikari und bago88 beim Original. / Taken from open pull requests by Yezun-hikari and bago88 on the original project.

### 🇩🇪 Deutsch

**Verbessert**

- **Warteschlange:** Die Geschwindigkeit ist der Durchschnitt der letzten 10 Sekunden und springt nicht mehr ständig hin und her.

**Behoben**

- **BurningSeries:** Der Download-Dialog zeigt die Hoster aller Sprachen einer Folge, vorher nur die der Standardsprache.
- **FilmPalast:** Doppelfolgen wie `S01E07E8` werden als Folge ihrer Serie erkannt.
- Der Vidara-Mirror `odysseusa.cc` wird auch am Hostnamen erkannt.

### 🇬🇧 English

**Improved**

- **Queue:** the speed is the average of the last 10 seconds and no longer keeps jumping.

**Fixed**

- **BurningSeries:** the download dialog lists the hosters of every language of an episode, before only those of the default language.
- **FilmPalast:** double episodes such as `S01E07E8` are recognised as an episode of their show.
- The Vidara mirror `odysseusa.cc` is also recognised by its host name.

## 5.27.2

### 🇩🇪 Deutsch

**Behoben**

- **Tonspuren:** Bei AVI-Dateien tat „Eintragen“ nichts, weil AVI keine Sprache speichern kann. Die Datei wird jetzt dabei verlustfrei zu MKV umgepackt.
- **Tonspuren:** Wurde eine Datei seit der Prüfung ersetzt, blieb ihr alter Eintrag stehen und ließ sich nicht eintragen. Gelöschte Dateien verschwinden jetzt aus der Liste, geänderte werden beim Eintragen neu eingelesen.

### 🇬🇧 English

**Fixed**

- **Audio language:** *Save* did nothing for AVI files, because AVI cannot hold a language. The file is now packed as MKV on the way, without any loss.
- **Audio language:** when a file was replaced since the check, its old entry stayed and could not be saved. Removed files now leave the list, changed ones are read again when you save.

## 5.27.1

### 🇩🇪 Deutsch

**Verbessert**

- **Startseite am Handy:** Die Seitenauswahl ist eine Zeile zum Wischen statt vier Zeilen.
- **Auto-Sync:** Die Vorschau auf den nächsten Lauf ist ein eigener Knopf und nicht mehr im Menü versteckt.

**Behoben**

- Bei leerer Bibliothek war das Bild zusammengequetscht.

### 🇬🇧 English

**Improved**

- **Home page on phones:** the sites are one row to swipe instead of four rows.
- **Auto-Sync:** the preview of the next run has its own button and no longer hides in the menu.

**Fixed**

- The picture of an empty library was squeezed.

## 5.27.0

### 🇩🇪 Deutsch

**Neu**

- **Ruhezeit für Telegram:** In der gewählten Zeit kommen Nachrichten an, aber ohne Ton.
- **Kleine Anfragen ohne Freigabe:** Du legst fest, wie viele Folgen jeder Benutzer pro Tag ohne Freigabe laden darf. Alles darüber wartet wie bisher auf einen Admin.
- **Anfragen je Konto:** Admins sehen auf der Anfragen-Seite, wer in den letzten 7 Tagen wie viel angefragt hat.

### 🇬🇧 English

**New**

- **Quiet hours for Telegram:** messages still arrive in the chosen time, but without a sound.
- **Small requests without approval:** you set how many episodes each user may load per day without approval. Everything beyond waits for an admin as before.
- **Requests for each account:** admins see on the requests page who asked for how much in the last 7 days.

## 5.26.0

### 🇩🇪 Deutsch

**Neu**

- **Eigene Vorgaben je Konto:** Unter „Mein Konto“ → „Meine Downloads“ wählt jeder, mit welcher Sprache und Bibliothek der eigene Download-Dialog startet.

### 🇬🇧 English

**New**

- **Defaults for each account:** under "My account" → "My downloads" everybody picks the language and library their own download dialog starts with.

## 5.25.0

### 🇩🇪 Deutsch

**Neu**

- **Sicherung und Wiederherstellung:** Plus sichert Warteschlange, Verlauf, Merkliste, Konten, Zuordnungen und Einstellungen jeden Tag und nach jedem Update. Unter Einstellungen → Erweitert → Sicherung lässt sich ein Stand herunterladen oder zurückholen.
- **Zuletzt gesehen:** Mit einem Jellyfin-API-Schlüssel stehen unter „Fehlende Folgen“ die Serien oben, die zuletzt jemand gesehen hat, samt den noch übrigen Folgen.

### 🇬🇧 English

**New**

- **Backup and restore:** Plus backs up the queue, history, watch list, accounts, matches and settings every day and after every update. Under Settings → Advanced → Backup you can download a state or bring one back.
- **Watched lately:** with a Jellyfin API key the series somebody watched lately come first under "Missing episodes", with the number of episodes left.

## 5.24.0

### 🇩🇪 Deutsch

**Neu**

- **Früher schauen:** Der Webhook meldet auf Wunsch schon die erste fertige Folge und danach höchstens alle 10, 30 oder 60 Minuten. Jellyfin oder Plex zeigt sie dann, während der Rest der Staffel noch lädt. Zu finden unter Einstellungen → Benachrichtigungen → Webhook → Wann.

**Behoben**

- **Versetzter Ton:** Eine Korrektur schneidet keinen hörbaren Ton mehr am Anfang ab. Bisher kam er auch mit „Rückgängig“ nicht zurück. Verschiebungen über 2 Sekunden klappen jetzt. „Rückgängig“ bleibt außerdem erhalten, wenn sich nur die Sprachangabe ändert.
- **Laufwerk weg:** Bleibt nur der leere Ordner eines Laufwerks übrig, lädt die App nicht mehr auf die Systemplatte.
- Eine zusätzliche Tonspur mit einer Lücke wird abgelehnt und beim nächsten Anbieter geladen.
- Kurze Aussetzer oder ein Verbindungslimit beim Hoster gelten nicht mehr als fehlender Videoteil.
- Ist AniWorld oder s.to nicht erreichbar, steht das in der Bibliothek, statt dass der alte Stand ohne Hinweis stehen bleibt.
- Downloads von der Schwesterseite finden ihre Datei auch mit der Auflösung im Dateinamen.
- Ordnerpfade in Fehlertexten der Warteschlange sehen nur noch Admins.
- MegaKino-Adressen können nicht mehr ins eigene Netz zeigen, auch nicht über das DNS.
- Die Einstellungen für Benachrichtigungen passen auf den Handy-Bildschirm.

### 🇬🇧 English

**New**

- **Watch earlier:** the webhook can report the first finished episode at once, and then every 10, 30 or 60 minutes at most. Jellyfin or Plex shows it while the rest of the season is still loading. Find it under Settings → Notifications → Webhook → When.

**Fixed**

- **Tracks out of time:** a correction no longer cuts off audible sound at the start. So far even "Undo" could not bring it back. Shifts of more than 2 seconds work now. "Undo" also stays available when only the language tag changes.
- **Drive gone:** when only the empty folder of a drive is left, the app no longer downloads to the system disk.
- An additional audio track with a gap is refused and loaded from the next provider.
- Short dropouts or a connection limit of the hoster no longer count as a missing part of the video.
- When AniWorld or s.to cannot be reached, the library says so instead of silently keeping the old state.
- Downloads from the sister site find their file with the resolution in the file name as well.
- Only admins see folder paths in the error texts of the queue.
- MegaKino addresses can no longer point into your own network, not even through DNS.
- The notification settings fit the phone screen.

## 5.23.0

### 🇩🇪 Deutsch

**Neu**

- **Passwort ändern:** Jeder ändert sein Passwort unter „Mein Konto“ im Kontomenü. Admins vergeben in der Benutzerverwaltung ein neues. Alle anderen Geräte des Kontos werden dabei abgemeldet.
- **Wiederholen in der Glocke:** Fehlgeschlagene Downloads lassen sich direkt aus der Benachrichtigung neu starten.
- **Solange mit Untertiteln:** Merklisten-Serien laden auf Wunsch schon Folgen mit deutschen Untertiteln. Die Synchro kommt nach, sobald es sie gibt. Der Haken sitzt unter „Verbessern“ → „Wartet“.
- **Platzbedarf im Download-Dialog:** Unter der Folgenliste steht, wie viel Platz die Auswahl ungefähr braucht, und ob er reicht.

**Behoben**

- Kalender-Abo unter Windows: Die Uhrzeiten stimmen jetzt auch dort.
- Die Benutzerverwaltung passt wieder auf den Handy-Bildschirm.

### 🇬🇧 English

**New**

- **Change your password:** everybody changes their own password under "My account" in the account menu. Admins set a new one in the user management. All other devices of the account are signed out.
- **Retry in the bell:** failed downloads can be started again right from the notification.
- **Subtitles until then:** series on the watch list can load episodes with German subtitles for now. The dub follows once it is out. The tick is under "Improve" → "Waiting".
- **Room needed in the download dialog:** below the episode list you see roughly how much room the selection takes, and whether it fits.

**Fixed**

- Calendar subscription on Windows: the times are right there as well.
- The user management fits the phone screen again.

## 5.22.0

### 🇩🇪 Deutsch

**Neu**

- **Kalender-Abo:** Die Termine deiner Serien lassen sich in der Kalender-App auf dem Handy abonnieren. Die Adresse gibt es auf der Seite Kalender.
- **Versetzter Ton:** „Verbessern“ → „Tonspuren“ findet Dateien, bei denen eine Sprache zu früh oder zu spät läuft, und schiebt sie ohne Umwandeln an die richtige Stelle. Das lässt sich zurücknehmen.

**Behoben: Downloads und Bibliothek**

- Fehlten beim Hoster Teile eines Videos, entstand eine Datei mit Lücken, die sogar eine gute alte ersetzen konnte. Jetzt kommt der nächste Hoster dran.
- Eine Tonspur, die mittendrin endet, wird nicht mehr in eine Folge eingebaut.
- Ist eine Bibliothek gerade nicht eingehängt oder ein Ordner nicht lesbar, werden ihre Folgen nicht mehr doppelt geladen. Fehlt das Ziellaufwerk, startet der Download nicht.
- Alte Dateien, die während eines Tauschs oder einer Reparatur zur Seite gelegt sind, lassen sich nicht mehr versehentlich löschen.
- Von doppelten Dateien wird nur noch eine gelöscht, wenn sich eine andere abspielen lässt.
- Die Warteschlange bleibt nicht mehr stehen, wenn das Ende eines Downloads nicht gespeichert werden konnte.
- Defekte Dateien halten einen Tausch nicht mehr endlos offen, und ein Absturz mitten im Tausch lässt keine alte Datei mehr liegen.
- Auto-Sync läuft bei der Umstellung auf Winterzeit nicht mehr in Dauerschleife.
- Merkliste: Folgen, die schon da waren, werden nicht bei jeder Prüfung neu eingereiht. „Ignorieren“ während einer Prüfung bleibt bestehen.
- Kommt ein Film von einem Spiegel, behält er auch mit `{resolution}` im Namen seinen Dateinamen.

**Behoben: Mehrere Benutzer**

- Wächst eine Anfrage, während ein Admin sie ansieht, muss er sie noch einmal ansehen, bevor er sie freigibt.
- Benutzer, die fragen müssen, können abgebrochene Downloads nicht mehr selbst neu starten und keine abgeschalteten Seiten nutzen.
- Jeder Benutzer hat eigene Gelesen-Marken in der Glocke, und Speicherpfade sehen nur noch Admins.
- Viele Anmeldeversuche im selben Moment zählen jetzt alle, und der SSO-Admin wird am genauen Namen erkannt.
- Links zu MegaKino können nicht mehr auf Adressen im eigenen Netz führen.

### 🇬🇧 English

**New**

- **Calendar subscription:** subscribe to the dates of your series in the calendar app on your phone. The address is on the Calendar page.
- **Tracks out of time:** "Improve" → "Audio tracks" finds files in which one language runs early or late and moves it into place without encoding anything. It can be taken back.

**Fixed: downloads and library**

- When a hoster had lost parts of a video, the result was a file with holes that could even replace a good old one. Now the next hoster is tried.
- An audio track that ends half way is no longer added to an episode.
- When a library is not mounted or a folder cannot be read, its episodes are no longer downloaded twice. When the target drive is missing, the download does not start.
- Old files set aside during a swap or a repair can no longer be deleted by accident.
- One of several duplicates is only deleted when another one can be played.
- The queue no longer stops when the end of a download could not be saved.
- Damaged files no longer keep a swap open forever, and a crash during a swap no longer leaves the old file behind.
- Auto-Sync no longer runs in a loop when the clocks go back.
- Watch list: episodes that were there already are not queued again by every check. "Ignore" during a check lasts.
- A film from a mirror keeps its file name, also with `{resolution}` in the name.

**Fixed: several users**

- When a request grows while an admin looks at it, they have to look again before approving it.
- Users who have to ask can no longer restart cancelled downloads or use sites that are switched off.
- Every user has their own read marks in the bell, and only admins see storage paths.
- Many sign-in attempts at the same moment now all count, and the SSO admin is recognised by the exact name.
- MegaKino links can no longer lead to addresses in your own network.

## 5.21.1

### 🇩🇪 Deutsch

Enthält alles aus 5.21.0, das keine eigene Release-Seite hat.

**Behoben**

- Befehle wie `aniworldplus config show` legen keine `.env` mehr an, wenn es noch keine gibt.

### 🇬🇧 English

Contains everything from 5.21.0, which has no release page of its own.

**Fixed**

- Commands such as `aniworldplus config show` no longer create a `.env` when there is none yet.

## 5.21.0

### 🇩🇪 Deutsch

**Neu**

- **Mediathek als neue Seite:** ARD, ZDF, ARTE, KiKA, ORF, SRF und die dritten Programme lassen sich durchsuchen und laden, kostenlos und legal, meist in Full HD. Serien wie „Charité“ oder „Babylon Berlin“ kommen mit allen Staffeln, Filme mit Jahr im Namen.
- Neun Rubriken zum Stöbern: Filme, Kinderfilme, Märchen, Krimis, Tatort, Dokus, Terra X, ARTE und Konzerte.
- Dieselbe Sendung bei mehreren Sendern erscheint nur einmal, in der besten Fassung. Audiodeskription, Gebärdensprache, andere Sprachen und Trailer werden ausgeblendet.
- „Verbessern“ sucht bessere Fassungen deiner Filme jetzt auch in der Mediathek, ebenso die Suche nach fehlenden Teilen einer Filmreihe.
- Abschalten geht unter Einstellungen → Seiten oder mit `ANIWORLD_ENABLE_MEDIATHEK=0`.

### 🇬🇧 English

**New**

- **Mediathek as a new site:** search and download from the German-language public broadcasters ARD, ZDF, ARTE, KiKA, ORF, SRF and the regional channels, free and legal, mostly in Full HD. Series such as “Charité” or “Babylon Berlin” come with all their seasons, films with the year in their name.
- Nine categories to browse: films, children's films, fairy tales, crime, Tatort, documentaries, Terra X, ARTE and concerts.
- A programme shown by several broadcasters is listed once, in its best version. Audio description, sign language, other languages and trailers are left out.
- “Improve” now looks for better versions of your films in the Mediathek too, and so does the search for missing parts of a film series.
- Turn it off under Settings → Sites or with `ANIWORLD_ENABLE_MEDIATHEK=0`.

## 5.20.0

### 🇩🇪 Deutsch

**Neu**

- **Zweite Sprache passt sich an:** Kommt zu einer vorhandenen Folge eine weitere Sprache dazu, vergleicht die App Musik und Geräusche beider Fassungen an acht Stellen und schiebt den Ton an die richtige Stelle, auch wenn Vorspann oder Abspann unterschiedlich lang sind.
- Fehlt mittendrin eine Szene, wird der Ton nicht mehr eingebaut. Bisher fiel das nur auf, wenn sich die Gesamtlänge unterschied. Deine Datei bleibt dann, wie sie ist.
- Der Abgleich braucht das Paket `numpy`. Im Docker-Image und in `aniworld-plus[all]` ist es dabei, sonst: `pip install "aniworld-plus[align]"`. Ohne das Paket entscheidet wie bisher die Länge.

### 🇬🇧 English

**New**

- **A second language now fits itself in:** when another language is added to an episode you already have, the app compares music and noises of both versions at eight spots and moves the sound to the right place, even when the opening or the credits differ in length.
- If a scene is missing in between, the sound is no longer added. Until now this was only noticed when the total length differed. Your file then stays as it is.
- This needs the package `numpy`. The Docker image and `aniworld-plus[all]` include it, otherwise: `pip install "aniworld-plus[align]"`. Without it the length decides, as before.

## 5.19.1

### 🇩🇪 Deutsch

**Behoben**

- Bei manchen MKV-Dateien übersah die App eine vorhandene Sprachangabe (`LANGUAGE` in Großbuchstaben). Sie standen deshalb unter **Tonsprache**, und beim Herunterladen galt ihre Sprache als unbekannt.
- **Tonsprache:** Noch nicht angehörte Dateien heißen jetzt „noch nicht geprüft“ statt „unsicher“.

### 🇬🇧 English

**Fixed**

- The app missed an existing language entry in some MKV files (`LANGUAGE` in capital letters). They were listed under **Audio language**, and downloads treated their language as unknown.
- **Audio language:** files that were not listened to yet are now called "not checked yet" instead of "not certain".

## 5.19.0

### 🇩🇪 Deutsch

**Neu**

- **Reiter „Tonsprache“** auf der Seite **Verbessern**: findet Dateien, deren Tonspur nicht sagt, welche Sprache sie hat, schlägt die Sprache vor und trägt sie auf Knopfdruck ein, für einen Titel oder mehrere auf einmal. Danach wählen Player wie Jellyfin die richtige Spur, und die App erkennt, was du schon hast.
- Der Vorschlag kommt aus dem Download-Verlauf, der gesprochenen Sprache oder dem Dateinamen. Was nicht eindeutig ist, bleibt dir überlassen.
- Bild und Ton werden nicht verändert, und jede Angabe lässt sich mit **Rückgängig** wieder entfernen.
- Die Spracherkennung ist ein Zusatz und läuft komplett auf deinem Gerät: `pip install "aniworld-plus[speech]"`. Im Docker-Image gibt es sie noch nicht, dort wählst du die Sprache selbst.

**Behoben**

- Die Weboberfläche konnte komplett hängen bleiben, wenn eine DNS-Abfrage nie beantwortet wurde. Solche Abfragen enden jetzt nach spätestens etwa 10 Sekunden.

### 🇬🇧 English

**New**

- **"Audio language" tab** on the **Improve** page: finds files whose audio track does not say which language it is in, suggests the language and saves it at the press of a button, for one title or several at once. Players such as Jellyfin then pick the right track, and the app knows what you already have.
- The suggestion comes from the download history, the spoken language or the file name. Whatever is not clear is left to you.
- Picture and sound are not changed, and every entry can be removed again with **Undo**.
- Speech recognition is an extra and runs entirely on your machine: `pip install "aniworld-plus[speech]"`. The Docker image does not have it yet, there you choose the language yourself.

**Fixed**

- The web UI could freeze completely when a DNS lookup was never answered. Such lookups now end after about 10 seconds at most.

## 5.18.1

### 🇩🇪 Deutsch

**Behoben**

- Die AniWorld-Suche zeigt wieder **alle** Treffer. Seit dem Umbau der Seite kamen höchstens 6 an.
- Alle 31 Genres von AniWorld stehen zur Auswahl, bisher waren es 11.
- Auto-Sync erkennt neue **Filme** und Specials einer Serie, die du schon hast.
- SerienStream: Folgen mit **Ger-Sub** werden erkannt und als „German Sub“ geladen. Staffeln, die es nur so gibt, waren bisher leer.
- Bild und Ton laufen nicht mehr auseinander, wenn ein Hoster ein Teilstück abgebrochen liefert: Es wird neu geladen. Getrennt gelieferte Tonspuren behalten ihren Abstand zum Bild.
- Eine zweite Sprache kommt nur noch in die vorhandene Datei, wenn beide Fassungen ungefähr gleich lang sind (höchstens 5 Sekunden Unterschied). Sonst versucht die App den nächsten Hoster und sagt am Ende, woran es lag. Deine Datei bleibt unverändert.
- Folgentitel stimmen auch, wenn es keinen deutschen Titel gibt, und Vidmoly antwortet wieder lesbar.
- Fehlermeldungen beim Webhook-Test und beim Einreihen verraten keine internen Einzelheiten mehr.

Danke an **Yezun-hikari** (Suche, Genres, Filme, Ger-Sub, Folgentitel, Vidmoly) und **HaiNick** (Ideen zum Tonversatz), deren Änderungen hier eingeflossen sind.

### 🇬🇧 English

**Fixed**

- The AniWorld search shows **all** results again. Since the site was rebuilt, at most 6 arrived.
- All 31 AniWorld genres can be picked, so far there were 11.
- Auto-Sync recognises new **movies** and specials of a series you already have.
- SerienStream: episodes with **Ger-Sub** are recognised and downloaded as "German Sub". Seasons available only that way used to be empty.
- Picture and sound no longer drift apart when a hoster cuts a segment short: it is downloaded again. Audio delivered separately keeps its distance to the picture.
- A second language is only added to an existing file when both versions are about the same length (at most 5 seconds apart). Otherwise the app tries the next hoster and finally says what went wrong. Your file stays unchanged.
- Episode titles are right even without a German title, and Vidmoly answers are readable again.
- Error messages of the webhook test and of queueing no longer reveal internal details.

Thanks to **Yezun-hikari** (search, genres, movies, Ger-Sub, episode titles, Vidmoly) and **HaiNick** (ideas on audio sync), whose changes went into this.

## 5.18.0

### 🇩🇪 Deutsch

**Neu**

- **Telegram lässt sich in den Einstellungen einrichten** (Benachrichtigungen → Telegram): Token einfügen, **Chat finden** drücken, Test senden. Ein Neustart ist nicht nötig, die bisherige Datei geht weiter.
- **Hinweis auf neue Versionen:** Unten bei der Versionsnummer steht „Update verfügbar“, ein Klick zeigt, was neu ist und wie du aktualisierst. Die Abfrage bei GitHub lässt sich in den Einstellungen abschalten.
- Du wählst, was gemeldet wird: Captchas, bessere Versionen, deutsche Synchros, neue Anfragen und fertige Downloads.
- Die Meldungen kommen in der Sprache der Oberfläche, bisher waren sie immer deutsch.

### 🇬🇧 English

**New**

- **Telegram can be set up in the settings** (Notifications → Telegram): paste the token, press **Find chat**, send a test. No restart needed, the file used so far keeps working.
- **Notice about new versions:** "Update available" appears next to the version number, a click shows what is new and how to update. The question to GitHub can be switched off in the settings.
- You choose what is reported: captchas, better versions, German dubs, new requests and finished downloads.
- Messages use the language of the web UI, so far they were always German.

## 5.17.0

### 🇩🇪 Deutsch

**Neu**

- Neue Seite **Verbessern**: fehlende Folgen, bessere Versionen und alles, was noch auf die Synchro wartet, in drei Reitern. Fehlende Folgen lassen sich für mehrere Serien auf einmal laden, bessere Versionen zeigen *Jetzt* und *Neu* nebeneinander.
- Ein Klick auf eine Serie in der Bibliothek öffnet sie neben der Liste, mit allen Staffeln und Folgen. Du kannst alles Fehlende laden oder nur einzelne Folgen antippen.

**Verbessert**

- Die Bibliothek ist aufgeräumt: vier Kacheln, eine Suche und ein Knopf **Filter** ersetzen die vielen Knöpfe. Schilder tragen nur noch Titel, bei denen etwas zu tun ist.
- Die Merkliste ist jetzt der Reiter **Wartet** auf der Seite **Verbessern**. Alte Links führen dorthin.
- Neue Installationen zeigen zuerst alle Ordner der Bibliothek.

**Behoben**

- Ein gewählter Filter der Bibliothek war nach dem Neuladen der Seite wieder weg.

### 🇬🇧 English

**New**

- New page **Improve**: missing episodes, better versions and everything that still waits for its dub, in three tabs. Missing episodes can be loaded for several series at once, better versions show *Now* and *New* side by side.
- A click on a series in the library opens it beside the list, with all seasons and episodes. Load all that is missing or tap single episodes.

**Improved**

- The library is tidier: four tiles, one search and a **Filter** button replace the many buttons. Only titles that need something carry a label.
- The watch list is now the **Waiting** tab of the **Improve** page. Old links lead there.
- New installations show all library folders first.

**Fixed**

- A picked library filter was gone after reloading the page.

## 5.16.1

### 🇩🇪 Deutsch

**Verbessert**

- Der Kalender ist sofort da: Plus zeigt den zuletzt gelesenen Stand und frischt ihn im Hintergrund auf. Bisher wartete die Seite auf aniworld.to, s.to und das Durchsuchen der Bibliothek. Ändert sich etwas, erneuert sich die offene Seite von selbst.

### 🇬🇧 English

**Improved**

- The calendar opens at once: Plus shows what it read last and refreshes it in the background. Until now the page waited for aniworld.to, s.to and a scan of the library. If something changed, the open page updates itself.

## 5.16.0

### 🇩🇪 Deutsch

**Neu**

- Bessere Fassungen werden schneller gefunden: Plus liest die Listen der neuesten Uploads von Moflix und MegaKino. Steht dort ein Film, für den du auf eine bessere Fassung wartest, wird er beim nächsten Lauf geprüft (alle 6 Stunden) statt erst nach bis zu einer Woche.
- Die Vollständigkeitsprüfung läuft einmal pro Woche von selbst, möglichst nachts, sobald du sie einmal von Hand gestartet hast. `ANIWORLD_COMPLETENESS_DAYS` ändert den Abstand, `0` schaltet es ab.
- Jede Version hat ab jetzt Release-Notes auf Deutsch und Englisch ([#23](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/23)).

**Behoben**

- Wurde die Prüfung gestartet, während gerade ein einzelner Titel geprüft wurde, zeigte die Bibliothek dauerhaft eine laufende Prüfung an.

### 🇬🇧 English

**New**

- Better copies are found sooner: Plus reads the lists of latest uploads from Moflix and MegaKino. A film you are waiting on is checked at the next run (every 6 hours) instead of after up to a week.
- The completeness check runs on its own once a week, at night when possible, after you started it by hand once. `ANIWORLD_COMPLETENESS_DAYS` changes the interval, `0` switches it off.
- Every version now has release notes in German and English ([#23](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/23)).

**Fixed**

- Starting the check while a single title was being checked left the library showing a running check forever.

## 5.15.2

### 🇩🇪 Deutsch

**Behoben**

- Beim Tausch gegen eine bessere Fassung bleibt der alte Film abspielbar, bis der neue Download wirklich beginnt.
- Ein älterer, fehlgeschlagener Tausch lässt sich gefahrlos wiederholen und legt keine zweite Kopie mehr an.
- Lehnt ein Server Anfragen ab, wird sofort der nächste genommen.
- Ignorierte Folgen bleiben auch bei Auto-Sync über den Kalender ignoriert.
- MegaKino: Staffeln überschreiben sich nicht mehr, wenn die Namensvorlage keine Staffel enthält (von Yezun-hikari).
- Die Verlaufsseite ist am PC nicht mehr zu breit.

### 🇬🇧 English

**Fixed**

- When a film is swapped for a better copy, the old one stays playable until the new download really starts.
- An older failed swap can be retried safely and no longer creates a second copy.
- When a server refuses requests, the next one is used at once.
- Ignored episodes stay ignored when Auto-Sync follows the calendar.
- MegaKino: seasons no longer overwrite each other when the naming template has no season (by Yezun-hikari).
- The history page is no longer too wide on a PC.

## 5.15.1

### 🇩🇪 Deutsch

**Behoben**

- Die Vollständigkeitsprüfung bleibt unter dem Suchlimit der Seiten und macht eine Pause, wenn die Suche mehrmals scheitert (gefunden von Yezun-hikari).
- Ein Ordnername aus nur einem Wort passt nicht mehr mitten in einen fremden Titel (gefunden von Yezun-hikari).
- Eine Serienseite ohne Folgen gilt als Fehler und nicht mehr als vollständig (gefunden von Yezun-hikari).

### 🇬🇧 English

**Fixed**

- The completeness check stays below the sites' search limit and pauses when searches keep failing (found by Yezun-hikari).
- A one-word folder name no longer matches the middle of another title (found by Yezun-hikari).
- A series page without episodes counts as an error, no longer as complete (found by Yezun-hikari).

## 5.15.0

### 🇩🇪 Deutsch

**Neu**

- Filmreihen: Die Bibliothek zeigt, welche Teile einer Reihe dir fehlen.
- Filme werden über die IMDb-Nummer zugeordnet, wenn die Seite sie nennt.

### 🇬🇧 English

**New**

- Film series: the library shows which parts of a series you are missing.
- Films are matched by IMDb number where the site names it.

## 5.14.0

### 🇩🇪 Deutsch

**Neu**

- Kalender mit den kommenden Folgen von AniWorld und SerienStream, deine Serien sind markiert.
- Auto-Sync lädt auch neue Folgen, die in den Kalendern stehen.
- Nachricht, sobald eine deutsche Synchro einen Termin hat.
- Schnellere Downloads von MegaKino und der Hoster Uqload für Moflix.

### 🇬🇧 English

**New**

- Calendar with the upcoming episodes of AniWorld and SerienStream, your series are marked.
- Auto-Sync also loads new episodes listed in the calendars.
- Message as soon as a German dub gets a date.
- Faster downloads from MegaKino, and the Uqload hoster for Moflix.

## 5.13.0

### 🇩🇪 Deutsch

**Neu**

- Serien von FilmPalast und MegaKino werden als Serie mit der richtigen Staffel gespeichert (von Yezun-hikari).
- FilmPalast auf Englisch, Untertitel-Fassungen bei BurningSeries, Sprache und Genres bei Kinox (von Yezun-hikari).
- Weitere Adresse für den Hoster Gupload (von Yezun-hikari).

### 🇬🇧 English

**New**

- Series from FilmPalast and MegaKino are saved as series with the right season (by Yezun-hikari).
- FilmPalast in English, subtitled versions on BurningSeries, language and genres on Kinox (by Yezun-hikari).
- Another address for the Gupload hoster (by Yezun-hikari).

## 5.12.42

### 🇩🇪 Deutsch

**Behoben**

- Alte s.to-Links funktionieren auch, wenn der Player eine Bestätigung verlangt.
- Die Startseite zeigt nur noch bekannte Fehlertexte.

### 🇬🇧 English

**Fixed**

- Old s.to links work when the player asks for verification.
- The start page shows known error texts only.

## 5.12.41

### 🇩🇪 Deutsch

**Behoben**

- Meldet ein Hoster zu viele Anfragen, macht Plus eine Pause und nutzt weniger Verbindungen, statt den Download abzubrechen.
- Ein in der Warteschlange wiederholter Tausch tauscht die Datei auch wirklich.

### 🇬🇧 English

**Fixed**

- When a hoster reports too many requests, Plus pauses and uses fewer connections instead of failing the download.
- A failed swap retried in the queue swaps the file again.

## 5.12.40

### 🇩🇪 Deutsch

**Geändert**

- Ein Lauf prüft jetzt alle fälligen Filme.

**Behoben**

- Ein Klick während der Suche nach besseren Fassungen hat Vorrang vor ihrem Ergebnis.

### 🇬🇧 English

**Changed**

- One run now checks every film that is due.

**Fixed**

- A click during the search for better copies wins over its result.

## 5.12.39

### 🇩🇪 Deutsch

**Neu**

- Ignorierte Filme werden eingeklappt und lassen sich zurückholen.

**Geändert**

- Die Suche nach besseren Fassungen fragt bei ausbleibender Antwort erneut, misst die echte Bitrate und nennt verlorene Tonspuren.
- Alle Genres von MegaKino werden erkannt.

### 🇬🇧 English

**New**

- Ignored films fold away and can be taken back.

**Changed**

- The search for better copies asks again when there was no answer, measures the real bitrate and names sound that would be lost.
- Every MegaKino genre is recognised.

## 5.12.38

### 🇩🇪 Deutsch

**Behoben**

- Eine Reihe auf der Startseite behält ihre letzte Liste, wenn die Seite ablehnt. Moflix wird ein zweites Mal gefragt.

### 🇬🇧 English

**Fixed**

- A start page row keeps its last list when the site refuses. Moflix is asked a second time.

## 5.12.37

### 🇩🇪 Deutsch

**Geändert**

- Fehlt eine Sprache, wird das verständlich erklärt.

**Behoben**

- VOE: Die einzige Tonspur wird genommen, auch wenn sie keine Sprache nennt.

### 🇬🇧 English

**Changed**

- A missing language is explained clearly.

**Fixed**

- VOE: the only audio track is used even when it names no language.

## 5.12.36

### 🇩🇪 Deutsch

**Neu**

- Bessere Fassungen für die ganze Bibliothek: Kinoaufnahmen, defekte Dateien und Filme unter 1080p. Treffer werden erst gemessen, dann angeboten.
- Weitere Adresse für den Hoster Vidara.

### 🇬🇧 English

**New**

- Better copies for the whole library: cinema recordings, broken files and films below 1080p. Hits are measured before they are offered.
- Another address for the Vidara hoster.

## 5.12.35

### 🇩🇪 Deutsch

**Behoben**

- Das Häkchen für vorhandene Titel ignoriert die Art des Bindestrichs und Zusätze wie „(Extended)“.

### 🇬🇧 English

**Fixed**

- The badge for titles you own ignores the dash style and labels like "(Extended)".

## 5.12.34

### 🇩🇪 Deutsch

**Neu**

- Vorhandene Titel werden auch am Namen in `movie.nfo` und `tvshow.nfo` erkannt, nicht nur am Ordnernamen.

### 🇬🇧 English

**New**

- Titles you own are also recognised by the name in `movie.nfo` and `tvshow.nfo`, not only by the folder name.

## 5.12.33

### 🇩🇪 Deutsch

**Geändert**

- Klare Meldung, wenn MoflixClick ein Video nicht mehr hat.

### 🇬🇧 English

**Changed**

- Clear message when MoflixClick no longer has a video.

## 5.12.32

### 🇩🇪 Deutsch

**Neu**

- Anmeldung, Anfragen und Jellyfin-Login lassen sich in den Einstellungen schalten.
- Anleitung zu Benutzern und Anfragen im Wiki.

### 🇬🇧 English

**New**

- Login, requests and Jellyfin sign-in can be switched in the settings.
- Guide to users and requests in the wiki.

## 5.12.31

### 🇩🇪 Deutsch

**Sicherheit**

- Anfragen geben nur noch feste Fehlertexte aus.

### 🇬🇧 English

**Security**

- Requests return fixed error texts only.

## 5.12.30

### 🇩🇪 Deutsch

**Neu**

- Benutzer verwalten nur ihre eigenen Downloads. Reihenfolge und Aufräumen sind Admins vorbehalten.
- `ANIWORLD_WEB_SESSION_DAYS` legt fest, wie lange eine Anmeldung gilt.

**Behoben**

- Anfragen gehen jetzt auch für MegaKino, Kinox und Moflix.

### 🇬🇧 English

**New**

- Users manage only their own downloads. Order and clean-up are for admins.
- `ANIWORLD_WEB_SESSION_DAYS` sets how long a login lasts.

**Fixed**

- Requests now work for MegaKino, Kinox and Moflix too.

## 5.12.29

### 🇩🇪 Deutsch

**Neu**

- Anfragen: Benutzer wünschen sich Titel, Admins geben sie frei oder lehnen mit Begründung ab.
- Anmeldung mit dem Jellyfin-Konto.

**Geändert**

- Das Ausweichen auf die Schwesterseite vergleicht Folgentitel genauer.

### 🇬🇧 English

**New**

- Requests: users ask for titles, admins approve them or decline with a reason.
- Sign in with your Jellyfin account.

**Changed**

- Falling back to the sister site compares episode titles more carefully.

## 5.12.28

### 🇩🇪 Deutsch

**Behoben**

- Fehlt die gewünschte Tonspur, wird das gemeldet, statt still eine andere Sprache zu laden.
- Eine unlesbare Zieldatei wird beiseitegelegt, statt den Download zu blockieren.
- Der Tausch gegen die deutsche Synchro wurde vom eigenen Schutz vor Doppelten blockiert.

**Sicherheit**

- s.to wird nur noch mit geprüftem Zertifikat abgerufen, und nur http(s)-Adressen gehen an Player und ffmpeg.

### 🇬🇧 English

**Fixed**

- A missing audio track is reported instead of silently loading another language.
- An unreadable target file is moved aside instead of blocking the download.
- Swapping to the German dub was blocked by the duplicate protection.

**Security**

- s.to is only fetched with a verified certificate, and only http(s) addresses reach the player and ffmpeg.

## 5.12.27

### 🇩🇪 Deutsch

**Sicherheit**

- Die Schnittstelle für bessere Versionen gibt nur noch feste Fehlertexte aus.

### 🇬🇧 English

**Security**

- The API for better versions returns fixed error texts only.

## 5.12.26

### 🇩🇪 Deutsch

**Behoben**

- Bessere Versionen: Filme mit Kinoton zählen nicht mehr als fertige HD-Fassung.
- Kein automatischer Tausch bei angehaltener Warteschlange. Hängt ein Tausch 48 Stunden, kommt die alte Datei zurück.
- Auto-Sync lässt Folgen in Ruhe, die gerade getauscht werden.

### 🇬🇧 English

**Fixed**

- Better versions: films with cinema sound no longer count as the finished HD copy.
- No automatic swap while the queue is paused. A swap stuck for 48 hours brings the old file back.
- Auto-Sync leaves episodes alone that are being swapped.

## 5.12.25

### 🇩🇪 Deutsch

**Neu**

- Bessere Versionen: Filme in Kinoqualität werden getauscht, sobald es sie in HD gibt.
- Folgen mit Untertiteln werden gemeldet, sobald die deutsche Synchro da ist. Getauscht wird per Knopf.

### 🇬🇧 English

**New**

- Better versions: films in cinema quality are swapped once an HD copy is out.
- Subtitled episodes are reported once the German dub is out. The swap is a button press.

## 5.12.24

### 🇩🇪 Deutsch

**Behoben**

- Zuordnung: Das Jahr im Ordnernamen zählt, „Fruits Basket (2019)“ findet jetzt das Remake.
- Alternativnamen aus dem Katalog werden erkannt, falsche gemerkte Treffer korrigiert.

### 🇬🇧 English

**Fixed**

- Matching: the year in the folder name counts, "Fruits Basket (2019)" now finds the remake.
- Alternative names from the catalogue are recognised, wrong remembered matches are corrected.

## 5.12.23

### 🇩🇪 Deutsch

**Neu**

- Neu geladene Ersatzdateien stehen sichtbar in der Warteschlange, mit Herkunft (Reparatur, Auto-Sync, Merkliste) ([#22](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/22)).
- Fälschlich als kaputt gemeldete Dateien lassen sich ignorieren ([#22](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/22)).

### 🇬🇧 English

**New**

- Replacement downloads show up in the queue with their origin (repair, Auto-Sync, watch list) ([#22](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/22)).
- Files wrongly reported as broken can be ignored ([#22](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/22)).

## 5.12.22

### 🇩🇪 Deutsch

**Sicherheit**

- Interne Anpassung für die Sicherheitsprüfung, keine Änderung in der Bedienung.

### 🇬🇧 English

**Security**

- Internal change for the security scan, nothing changes in use.

## 5.12.21

### 🇩🇪 Deutsch

**Neu**

- Folgen in einer anderen Bibliothek derselben Serie gelten nicht mehr als fehlend ([#19](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/19)).
- Die Serienseite zeigt den Ordnerpfad und die Dateinamen ([#20](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/20)).
- Abweichende Folgennummern werden markiert, Auto-Sync überspringt solche Titel ([#21](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/21)).

### 🇬🇧 English

**New**

- Episodes held by another library of the same series no longer count as missing ([#19](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/19)).
- The series page shows the folder path and file names ([#20](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/20)).
- Differing episode numbers are flagged, and Auto-Sync skips such titles ([#21](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/21)).

## 5.12.20

### 🇩🇪 Deutsch

**Geändert**

- Gelesene Meldungen der Glocke merkt sich der Server. Sie bleiben auf allen Geräten gelesen und ausgeblendet.

### 🇬🇧 English

**Changed**

- The server remembers which bell messages were read. They stay read and hidden on every device.

## 5.12.19

### 🇩🇪 Deutsch

**Geändert**

- Auto-Sync wartet bei Folgen, die immer wieder scheitern, 3 bis 24 Stunden bis zum nächsten Versuch.

### 🇬🇧 English

**Changed**

- Auto-Sync waits 3 to 24 hours before retrying episodes that keep failing.

## 5.12.18

### 🇩🇪 Deutsch

**Behoben**

- Von der Schwesterseite geladene Folgen wurden nicht erkannt und immer wieder neu eingereiht.

### 🇬🇧 English

**Fixed**

- Episodes loaded from the sister site were not recognised and queued again and again.

## 5.12.17

### 🇩🇪 Deutsch

**Neu**

- Scheitern alle Hoster, weicht der Download auf die Schwesterseite aus (AniWorld und SerienStream).

### 🇬🇧 English

**New**

- When every hoster fails, the download falls back to the sister site (AniWorld and SerienStream).

## 5.12.16

### 🇩🇪 Deutsch

**Behoben**

- Eine Staffel mit nur angekündigten Folgen zählt nicht mehr als fehlend ([#16](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/16)).

### 🇬🇧 English

**Fixed**

- A season with only announced episodes no longer counts as missing ([#16](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/16)).

## 5.12.15

### 🇩🇪 Deutsch

**Neu**

- Auto-Sync direkt per Wolke auf dem Poster schalten, dazu ein Filter für Auto-Sync an/aus ([#18](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/18)).

### 🇬🇧 English

**New**

- Switch Auto-Sync with the cloud on the poster, plus a filter for Auto-Sync on/off ([#18](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/18)).

## 5.12.14

### 🇩🇪 Deutsch

**Neu**

- Eine einzelne Serie lässt sich auf ihrer Seite neu prüfen ([#16](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/16)).

### 🇬🇧 English

**New**

- A single series can be checked again from its page ([#16](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/16)).

## 5.12.13

### 🇩🇪 Deutsch

**Neu**

- Optionaler Zwischenordner für laufende Downloads ([#17](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/17)).

**Behoben**

- Angekündigte s.to-Folgen gelten nicht mehr als fehlend ([#16](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/16)).

### 🇬🇧 English

**New**

- Optional staging folder for running downloads ([#17](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/17)).

**Fixed**

- Announced s.to episodes no longer count as missing ([#16](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/16)).

## 5.12.12

### 🇩🇪 Deutsch

**Behoben**

- Liegt eine Serie in zwei Ordnern, füllt Auto-Sync nur den volleren.
- „Zuletzt geprüft“ zeigt den letzten Auto-Sync-Lauf.

### 🇬🇧 English

**Fixed**

- When a series sits in two folders, Auto-Sync only fills the fuller one.
- "Last checked" shows the last Auto-Sync run.

## 5.12.11

### 🇩🇪 Deutsch

**Behoben**

- Korrekturen aus dem Original 5.8.5: Scheitert eine ganze Staffel, läuft die nächste weiter, und Staffel- und Folgenfehler werden getrennt gezählt.
- HLS-Downloads laden wachsende Playlists nach.

### 🇬🇧 English

**Fixed**

- Fixes from the original 5.8.5: when a whole season fails the next one goes on, and season and episode errors are counted separately.
- HLS downloads reload growing playlists.

## 5.12.10

### 🇩🇪 Deutsch

**Sicherheit**

- Die Sprachauswahl der Warteschlange gibt nur noch feste Fehlertexte aus.

### 🇬🇧 English

**Security**

- The queue's language selection returns fixed error texts only.

## 5.12.9

### 🇩🇪 Deutsch

**Neu**

- Eingereihte Folgen zeigen auf der Serienseite „In Warteschlange“ oder „Lädt“ statt „Fehlt“ ([#14](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/14)).

**Geändert**

- Beim Zuordnen gibt es sofort eine Rückmeldung ([#11](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/11)).

**Behoben**

- Eingefügte Links mit Unterstrichen und Großbuchstaben funktionieren ([#15](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/15)).

### 🇬🇧 English

**New**

- Queued episodes show "In queue" or "Downloading" on the series page instead of "Missing" ([#14](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/14)).

**Changed**

- Picking a match gives feedback right away ([#11](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/11)).

**Fixed**

- Pasted links with underscores and capitals work ([#15](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/15)).

## 5.12.8

### 🇩🇪 Deutsch

**Neu**

- Zuordnung von Hand sucht auf beiden Seiten und nimmt eingefügte Links an ([#11](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/11)).
- Folgen ohne Synchro lassen sich in einer anderen Sprache laden ([#13](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/13)).

### 🇬🇧 English

**New**

- Matching by hand searches both sites and accepts pasted links ([#11](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/11)).
- Episodes still waiting for a dub can be loaded in another language ([#13](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/13)).

## 5.12.7

### 🇩🇪 Deutsch

**Neu**

- Bibliotheksfilter lassen sich kombinieren, neu sind „Synchro kommt noch“ und „Vollständig bis auf Specials“ ([#12](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/12)).

### 🇬🇧 English

**New**

- Library filters can be combined, new ones are "Dub pending" and "Complete except specials" ([#12](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/12)).

## 5.12.6

### 🇩🇪 Deutsch

**Behoben**

- Serienseite: Knöpfe bei Dateiproblemen bleiben auch bei langen Dateinamen in der Karte ([#10](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/10)).

### 🇬🇧 English

**Fixed**

- Series page: the file health buttons stay inside the card with long file names ([#10](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/10)).

## 5.12.5

### 🇩🇪 Deutsch

**Geändert**

- Die Titellisten der Bibliothek werden im Browser gespeichert und sind schneller da.

### 🇬🇧 English

**Changed**

- The library's title lists are kept in the browser and show up faster.

## 5.12.4

### 🇩🇪 Deutsch

**Sicherheit**

- Korrekturen aus der automatischen Sicherheitsprüfung.

### 🇬🇧 English

**Security**

- Fixes from the automatic security scan.

## 5.12.3

### 🇩🇪 Deutsch

**Geändert**

- `--version` und die Startmeldungen nennen jetzt AniWorld-Downloader Plus.

### 🇬🇧 English

**Changed**

- `--version` and the banners now say AniWorld-Downloader Plus.

## 5.12.2

### 🇩🇪 Deutsch

**Geändert**

- Plus hat ein eigenes Python-Paket und lässt sich neben dem Original installieren ([#9](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/9)).

### 🇬🇧 English

**Changed**

- Plus has its own Python package and can be installed next to the original ([#9](https://github.com/darksoon/AniWorld-Downloader-Plus/issues/9)).

## 5.12.1

### 🇩🇪 Deutsch

**Neu**

- Wiki mit Anleitungen auf Deutsch und Englisch.

**Behoben**

- Jede Festplatte wird nur einmal angezeigt, und die Zahlen im Verlauf aktualisieren sich.
- Die Merkliste versucht gescheiterte Folgen erneut.

### 🇬🇧 English

**New**

- Wiki with guides in German and English.

**Fixed**

- Each disk is listed only once, and the numbers on the history page refresh.
- The watch list retries failed episodes.

## 5.12.0

### 🇩🇪 Deutsch

**Neu**

- Merkliste: Serie mit Stern markieren, Nachricht und Download, sobald sie auf Deutsch da ist.
- Bibliothek: einzelne Bibliotheken prüfen, Prüfung abbrechen, alle kaputten Dateien ersetzen.
- Die Serienseite zeigt Sprachflaggen pro Folge.

**Geändert**

- Der Verlauf fasst Wiederholungen zusammen und zeigt kurze Fehlergründe.
- Der Befehl heißt jetzt `aniworldplus`.

### 🇬🇧 English

**New**

- Watch list: star a series, get a message and the download once it is out in German.
- Library: check a single library, stop a check, replace all broken files.
- The series page shows language flags per episode.

**Changed**

- The history folds retries together and shows short error reasons.
- The command is now `aniworldplus`.

## 5.11.0

### 🇩🇪 Deutsch

**Geändert**

- Fehlendes laden läuft im Hintergrund mit Fortschrittsanzeige.
- Die Kommandozeile prüft Angaben genauer und passt sich schmalen Terminals an.

**Behoben**

- Eine nicht eingebundene Bibliothek verliert ihre Prüfergebnisse nicht mehr.
- Eingaben und Scrollposition bleiben beim automatischen Aktualisieren erhalten.

**Sicherheit**

- Strengere Prüfung von Einstellungen und Ausgaben aus dem Audit von Web und Kommandozeile.

### 🇬🇧 English

**Changed**

- Loading everything missing runs in the background with progress.
- The command line validates arguments and adapts to narrow terminals.

**Fixed**

- A library that is not mounted keeps its check results.
- Inputs and the scroll position survive automatic refreshes.

**Security**

- Stricter checks of settings and output from the web and command line audit.

## 5.10.0

### 🇩🇪 Deutsch

**Neu**

- Neue Oberfläche für Startseite, Einstellungen, Auto-Sync, Captcha und Benachrichtigungen, dazu ein App-Symbol.
- Die Startseite zeigt die Bibliothek mit fehlenden Folgen und den Speicherplatz.

### 🇬🇧 English

**New**

- New interface for the start page, settings, Auto-Sync, captcha and notifications, plus an app icon.
- The start page shows the library with missing episodes and the disk space.

## 5.9.0

### 🇩🇪 Deutsch

**Neu**

- Erste Veröffentlichung von AniWorld-Downloader Plus.

**Geändert**

- Das Docker-Image nutzt Python 3.15.

### 🇬🇧 English

**New**

- First release of AniWorld-Downloader Plus.

**Changed**

- The Docker image uses Python 3.15.
