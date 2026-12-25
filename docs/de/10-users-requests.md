# Benutzer & Anfragen

[← Auto-Sync & Merkliste](05-autosync-watchlist.md) · **English:** [Users & requests](../en/10-users-requests.md)

Alles auf dieser Seite ist **freiwillig**. Nach der Installation ist die Anmeldung aus: Jeder, der die Seite öffnen kann, darf alles, und Downloads starten sofort. Teilst du Plus mit Familie oder Freunden, kannst du Konten vergeben und Downloads vorher freigeben, ähnlich wie bei Jellyseerr.

## Einschalten und abschalten

**Einstellungen → Erweitert → Anmeldung und Anfragen**

<img src="../images/de/settings-access.webp" width="820">

| Schalter | Was er macht | Standard | `.env` |
| --- | --- | --- | --- |
| **Anmeldung verlangen** | Ohne Konto kommt niemand mehr rein. Gilt **nach einem Neustart**. | aus | `ANIWORLD_WEB_AUTH` |
| **Benutzer stellen Anfragen** | Downloads normaler Benutzer warten auf eine Freigabe. Aus: Jeder Benutzer lädt direkt. | an* | `ANIWORLD_REQUESTS` |
| **Anfragen pro Benutzer in 7 Tagen** | Obergrenze, `0` heißt unbegrenzt. | `0` | `ANIWORLD_REQUEST_LIMIT` |
| **Folgen pro Benutzer und Tag ohne Freigabe** | Kleine Anfragen laden sofort. Was nicht mehr ins Tageskontingent passt, wartet auf einen Admin. | `0` | `ANIWORLD_REQUEST_FREE_EPISODES` |
| **Jellyfin-Adresse** | Jellyfin-Konten können sich anmelden. Leer heißt aus. | leer | `ANIWORLD_JELLYFIN_URL` |
| **Jellyfin-Admins sind auch hier Admin** | Aus: Jellyfin-Konten sind immer normale Benutzer. | an* | `ANIWORLD_JELLYFIN_ADMINS` |

\* Wirkt nur, wenn die Anmeldung an ist (bzw. eine Jellyfin-Adresse eingetragen ist).

> **Nach dem Einschalten:** Gibt es noch kein Admin-Konto, legt es der **erste Besucher** an. Starte Plus neu und öffne die Seite gleich selbst, siehe [Einrichtung](02-first-setup.md).

Wurde Plus mit `--web-auth` gestartet, bleibt die Anmeldung an, egal was der Schalter sagt. Nimm dann die Option aus dem Startbefehl.

## Konten anlegen

Niemand braucht Jellyfin. Unter **Einstellungen → Erweitert → Benutzerverwaltung** legst du Konten mit Name und Passwort (mindestens 8 Zeichen) an:

<img src="../images/de/settings-users.webp" width="820">

| | Admin | Benutzer |
| --- | --- | --- |
| Suchen, Bibliothek und Verlauf ansehen | ja | ja |
| Herunterladen | direkt | über eine Anfrage, mit **Automatisch freigeben** direkt |
| Downloads abbrechen, wiederholen, Captcha lösen | alle | nur eigene |
| Reihenfolge ändern, pausieren, Fertige aufräumen | ja | nein |
| Bibliothek prüfen, Auto-Sync, Merkliste, Einstellungen | ja | nein |

Eine Selbstregistrierung gibt es nicht.

**Eigene Vorgaben:** Unter **Mein Konto → Meine Downloads** wählt jeder die Sprache und die Bibliothek, mit denen der eigene Download-Dialog startet. Ohne Auswahl gilt, was für alle eingestellt ist.

**Passwort ändern:** Jeder ändert seins über das Kontomenü oben rechts → **Mein Konto**. Hat es jemand vergessen, setzt ein Admin in der Benutzerverwaltung mit **Neues Passwort** ein neues. In beiden Fällen werden alle anderen Geräte dieses Kontos abgemeldet.

## Anmeldung mit Jellyfin

Trag die Adresse deines Jellyfin-Servers ein, zum Beispiel `http://jellyfin:8096`. Danach meldet sich jeder mit seinem Jellyfin-Namen und -Passwort an. Das Konto entsteht hier bei der ersten Anmeldung, das Passwort wird nicht gespeichert.

- Lokale Konten funktionieren daneben weiter. **Behalte ein lokales Admin-Konto**, damit du auch reinkommst, wenn Jellyfin aus ist.
- Ein lokales Konto hat Vorrang: Gibt es den Namen in beiden, geht die Anmeldung mit dem Jellyfin-Konto nicht.
- Wer in Jellyfin Admin wird oder es nicht mehr ist, ist es hier ab der nächsten Anmeldung.

Andere Anbieter (Authentik, Authelia, Keycloak …) gehen über [OIDC](08-configuration.md#oidc-single-sign-on).

## Eine Anfrage stellen

Für Benutzer sieht der Download-Dialog aus wie immer, nur steht dort **Auswahl anfragen**. Die Seite **Anfragen** zeigt, was daraus geworden ist:

<img src="../images/de/requests-user.webp" width="820">

| Stand | Bedeutung |
| --- | --- |
| Wartet auf Freigabe | Noch nicht entschieden, lässt sich zurückziehen. |
| Freigegeben, lädt | Steht in der Warteschlange. |
| Verfügbar | Fertig heruntergeladen. |
| Abgelehnt | Mit der Begründung des Admins. |
| Download fehlgeschlagen | Mindestens eine Folge fehlt, sie lässt sich in der Warteschlange wiederholen. |

Weitere Folgen derselben Serie kommen zur offenen Anfrage dazu, statt eine neue anzulegen.

## Anfragen freigeben

<img src="../images/de/requests-admin.webp" width="820">

- **Folgen anzeigen** zeigt genau, was geladen würde.
- Gibt es mehrere Bibliotheken, wählst du neben **Freigeben** das Ziel.
- **Ablehnen** fragt nach einer kurzen Begründung, die der Benutzer sieht.

Ist [Telegram](06-notifications-integrations.md) eingerichtet, kommt bei jeder neuen Anfrage eine Nachricht. Trag dafür unter `ANIWORLD_PUBLIC_URL` die Adresse ein, unter der du Plus öffnest, dann passt der Link darin.

## Gut zu wissen

- Mit Anmeldung brauchen Skripte einen **API-Schlüssel** (Einstellungen → Erweitert). Ohne Schlüssel antwortet nur `/api/health`.
- Hinter einem Reverse-Proxy (Traefik, nginx …) trag dessen Adresse unter `ANIWORLD_WEB_TRUSTED_PROXY` ein. Sonst teilen sich alle Benutzer die Sperre nach zu vielen Fehlversuchen.
- Eine Anmeldung hält einen Tag ohne Besuch. Mit `ANIWORLD_WEB_SESSION_DAYS=30` ist es ein Monat.

Weiter: **[Benachrichtigungen & Anbindungen →](06-notifications-integrations.md)**
