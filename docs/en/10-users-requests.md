# Users & requests

[← Auto-Sync & watch list](05-autosync-watchlist.md) · **Deutsch:** [Benutzer & Anfragen](../de/10-users-requests.md)

Everything on this page is **optional**. After the installation the login is off: everybody who can open the page may do everything, and downloads start right away. If you share Plus with family or friends, you can hand out accounts and approve downloads first, much like in Jellyseerr.

## Switching it on and off

**Settings → Advanced → Login and requests**

<img src="../images/en/settings-access.webp" width="820">

| Switch | What it does | Default | `.env` |
| --- | --- | --- | --- |
| **Require a login** | Nobody gets in without an account. Takes effect **after a restart**. | off | `ANIWORLD_WEB_AUTH` |
| **Users send requests** | Downloads of normal users wait for an approval. Off: every user downloads directly. | on* | `ANIWORLD_REQUESTS` |
| **Requests per user in 7 days** | Upper limit, `0` means no limit. | `0` | `ANIWORLD_REQUEST_LIMIT` |
| **Episodes per user and day without approval** | Small requests load right away. What no longer fits into the day waits for an admin. | `0` | `ANIWORLD_REQUEST_FREE_EPISODES` |
| **Jellyfin address** | Jellyfin accounts can sign in. Empty means off. | empty | `ANIWORLD_JELLYFIN_URL` |
| **Jellyfin admins are admins here** | Off: Jellyfin accounts are always normal users. | on* | `ANIWORLD_JELLYFIN_ADMINS` |

\* Only matters with the login on (or with a Jellyfin address set).

> **After switching it on:** without an admin account, the **first visitor** creates one. Restart Plus and open the page yourself right away, see [First setup](02-first-setup.md).

If Plus was started with `--web-auth`, the login stays on whatever the switch says. Remove the option from the start command.

## Creating accounts

Nobody needs Jellyfin. Create accounts with a name and a password (at least 8 characters) under **Settings → Advanced → User Management**:

<img src="../images/en/settings-users.webp" width="820">

| | Admin | User |
| --- | --- | --- |
| Search, look at the library and the history | yes | yes |
| Download | directly | through a request, directly with **Auto-approve** |
| Cancel and retry downloads, solve captchas | all | own ones only |
| Change the order, pause, clear finished ones | yes | no |
| Check the library, Auto-Sync, watch list, settings | yes | no |

There is no self-registration.

**Your own defaults:** under **My account → My downloads** everybody picks the language and the library their own download dialog starts with. Without a choice, what is set for everybody applies.

**Changing a password:** everybody changes their own in the account menu at the top right → **My account**. When somebody forgot theirs, an admin sets a new one with **New password** in the user management. Either way all other devices of that account are signed out.

## Signing in with Jellyfin

Enter the address of your Jellyfin server, for example `http://jellyfin:8096`. Everybody then signs in with their Jellyfin name and password. The account is created here at the first sign-in, the password is not stored.

- Local accounts keep working next to it. **Keep a local admin account**, so you get in while Jellyfin is down.
- A local account comes first: if both have the same name, the Jellyfin account cannot sign in.
- Whoever becomes a Jellyfin admin, or stops being one, changes here at the next sign-in.

Other providers (Authentik, Authelia, Keycloak …) work through [OIDC](08-configuration.md#oidc-single-sign-on).

## Sending a request

For users the download dialog looks the same, only the button says **Request selected**. The **Requests** page shows what became of it:

<img src="../images/en/requests-user.webp" width="820">

| State | Meaning |
| --- | --- |
| Waiting for approval | Not decided yet, can be withdrawn. |
| Approved, loading | In the download queue. |
| Available | Downloaded. |
| Declined | With the admin's reason. |
| Download failed | At least one episode is missing, retry it in the queue. |

More episodes of the same series are added to the open request instead of creating a new one.

## Approving requests

<img src="../images/en/requests-admin.webp" width="820">

- **Show episodes** lists exactly what would be downloaded.
- With several libraries, pick the target next to **Approve**.
- **Decline** asks for a short reason, which the user sees.

With [Telegram](06-notifications-integrations.md) set up you get a message for every new request. Set `ANIWORLD_PUBLIC_URL` to the address you open Plus with, so the link in it works.

## Good to know

- With the login on, scripts need an **API key** (Settings → Advanced). Without one only `/api/health` answers.
- Behind a reverse proxy (Traefik, nginx …) set `ANIWORLD_WEB_TRUSTED_PROXY` to its address. Otherwise all users share the lock after too many failed sign-ins.
- A sign-in lasts one day without a visit. `ANIWORLD_WEB_SESSION_DAYS=30` makes it a month.

Next: **[Notifications & integrations →](06-notifications-integrations.md)**
