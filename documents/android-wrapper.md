# E6: vesper's Android app, a thin wrapper around the page

Top-tier engineering plan, item E6 (decision Q6: "later; the page works"). On 2026-12-06 the owner
handed E6's download and design to the builder ("you only download (... E6 ...) also giving full
permission to take the best decision and complete everything"). Built 2026-12-09 on branch
`tt-e6-android`. **Not yet installed on a phone: building it is a session's work; installing it is
the owner's.**

## 1. What the plan asked, and what was already there

The plan asks for "a thin installed wrapper around the existing page: share target, a quick-capture
tile, the assistant gesture, and push that survives the phone's battery rules. No new logic on the
phone."

The W13 page (`documents/phone-continuity.md`) already covers half of that once Chrome installs it
as an app (a WebAPK):

| Asked | Where it comes from |
|---|---|
| Share target | already there: the page's manifest (`share_target`, POST `/share`) |
| Offline capture, queued and sealed | already there: `/capture`, `queue.js` |
| A Capture shortcut on the icon | already there: the manifest's `shortcuts` |
| Push | already there: Web Push through Google, content-free, sent `Urgency: high` with a TTL of an hour (`core/webpush.py`) |
| **A quick settings tile** | **new: needs a native app** (a web page cannot add a tile) |
| **The assistant gesture** | **new: needs a native app** (a web page cannot take the assistant role) |
| Push that survives battery rules | **new, in part**: a shortcut to the battery settings where the owner lets the browser that carries the notifications run unrestricted |

## 2. The design

**A native app with no logic and no permission.** `src/vesper/api/android_app/` holds two Java
classes and their resources:

- `Open` (an activity, translucent, finishes at once): the icon opens `https://<tailnet name>/`; the
  assistant gesture (`android.intent.action.ASSIST`) and the Capture shortcut open
  `https://<tailnet name>/capture`; the Notifications shortcut opens Android's battery optimisation
  list (`ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS`).
- `CaptureTile` (a `TileService`): a tap opens the capture box. **On a locked phone it asks for the
  phone to be unlocked first** (`unlockAndRun`), so the tile never shows the owner's page to whoever
  holds the phone.

The manifest declares **no `uses-permission` at all, not even the internet**: the app cannot reach
the network, read anything, or keep anything. It hands the phone's browser an address and the
installed page (or the browser) does the rest, with every rule of W13 and decision 12 unchanged:
the tailnet, the owner's login, pairing, unlocking, the fingerprint. Tests hold this: no
permission, no `java.net`, `WebView`, sockets, `SharedPreferences` or file writes in the code, and
no address but the one written in at build time.

**Why not a WebView or a Trusted Web Activity.** A WebView would be a second browser with its own
storage (a second pairing), no Web Push and no share target: logic on the phone. A Trusted Web
Activity needs Google's `androidx.browser` library, Digital Asset Links served from the tailnet
name, and Gradle. Opening the page's own addresses gets the same result with nothing to update.

**Why ASSIST qualifies.** Read from AOSP's
`role-controller/.../behavior/AssistantRoleBehavior.java` (2026-12-09): the assistant role's
qualifying packages are those with an assistant `VoiceInteractionService` **or** an exported
activity that answers `Intent.ACTION_ASSIST` with `MATCH_DEFAULT_ONLY` (so `CATEGORY_DEFAULT`).
`Open` is exactly that. Settings lists it under Default apps, Digital assistant app; the owner picks
it there. That the gesture (long-press home, or the corner swipe) then starts it is the framework's
dispatch, **not verified on a phone**.

**The tailnet name is written in at build time, never committed.** `vesper remote app build` takes
the name remote access was switched on with (`vesper remote on`), or `--host`, checks it with the
same rule as remote access (`remote.tailnet_name`: `*.ts.net`), and writes
`res/values/page.xml` into a scratch copy of the resources. A test holds that no `.ts.net` name is
in the committed sources.

## 3. The build kit (downloads approved by the owner, 2026-12-06)

No Gradle, no Android Studio, no library. Five programs from three archives, each pinned in
`core/androidapp.ARCHIVES` by size and SHA-256 and unpacked into `tools/android/`:

| Archive | Address | Size | Checked against |
|---|---|---|---|
| Microsoft Build of OpenJDK 21.0.13.1 (Windows x64) | `aka.ms/download-jdk/...` (served from `download.visualstudio.microsoft.com`) | 202,060,375 | Microsoft's own `.sha256sum.txt` |
| Android build-tools 36.1 (Windows) | `dl.google.com/android/repository/build-tools_r36.1_windows.zip` | 59,366,211 | the SHA-1 in Google's repository index (`repository2-3.xml`) |
| Android platform 36 r02 (only `android.jar` kept) | `dl.google.com/android/repository/platform-36_r02.zip` | 65,878,410 | the SHA-1 in Google's repository index |

All three were fetched through `web.download` (the egress gate on every hop; **no signed redirect is
needed**, unlike GitHub's release assets, which is why the JDK is Microsoft's and not Adoptium's),
matched their publishers' checksums, and their SHA-256 was pinned. `vesper remote app setup`
fetches what is missing (or takes archives already on the laptop, `--from FOLDER`), checks size
and SHA-256, and unpacks member by member: a member outside the archive's top folder, with `..`, a
drive letter or a backslash is refused (tested). A folder is renamed into place only whole, with a
`.pinned` mark holding its SHA-256; a half-unpacked one goes to the Recycle Bin on the next run.

**Found live:** renaming the unpacked folder failed at once (`WinError 5`): Windows' virus scan
holds a folder of new programs for a moment. The rename now waits, half a second at a time, up to
20 s (`_rename_when_free`, tested); on this laptop build-tools was held 5.5 s, the others not at all.
Unpacking all three took 10.0 s.

The programs are `KNOWN_BINARIES` (`android_java`, `android_javac`, `android_keytool`, `aapt2`,
`zipalign`); `d8.jar` and `apksigner.jar` run on that Java. They run only to build the owner's own
app.

## 4. The build

`core/androidapp.build`: `aapt2 compile` (the resources, the page's address, the page's own
192-pixel icon), `aapt2 link` against `android.jar` (minimum SDK 26, target 36, a version code one
above the last build), `javac --release 11`, `d8 --release`, the dex added to the package,
`zipalign`, then `apksigner sign` and `apksigner verify`.

**Signing.** The first build makes an RSA-3072 key in `data/phone/app/signing.p12` with `keytool`;
its password is random (32 bytes), kept in the vault as `android_signing_password`, and handed to
`keytool` and `apksigner` **only in an environment variable** (`-storepass:env`, `--ks-pass env:`;
a test holds that it is in no command line). A later build reuses the key, so the phone accepts it
as an update. A key whose password is gone from the vault is refused, never replaced (a new key
would mean uninstalling the app on the phone).

The signed app is kept as `data/phone/app/vesper.apk` beside `build.json` (tailnet name, version,
size, SHA-256, time; nothing else). Each build is one content-free trace row (`remote.app_build`;
`remote.app_setup` for the kit), counted apart as vesper's own commands.

**Measured** (AC, real kit, a made-up tailnet name in scratch, while another branch's full test
suite ran on the same laptop, so an upper bound): three builds 6.54, 4.35 and 4.19 s. The app is
25,174 bytes; `aapt2 dump badging`: `package: name='dev.vesper.phone'`, `targetSdkVersion:'36'`,
no `uses-permission`, launchable activity `dev.vesper.phone.Open`; `apksigner verify`: verifies,
schemes v2 and v3, one signer. `tests/test_android_app.py::test_a_real_build_...` repeats it with
`VESPER_TEST_ANDROID=1`.

## 5. Getting it onto the phone

The phone's page, Settings, shows **Install the Android app** on Android only. It fetches
`GET /api/phone/app` with the phone's token and saves it as `vesper.apk`; Android then asks the owner
before installing (allowing installs from the browser is the owner's step). The route
(`api/phone.android_app`) hands the app **only while remote access is on and only the app built
for that tailnet name, still the file that was built** (size and SHA-256 read again); another name
is a 409 with the command to rebuild, nothing built a 404 with the commands. Like every phone call
but handing things in, it needs an unlocked pairing (`remote.refusal`: 401 unknown, 423 known but
locked; tested).

## 6. The owner's steps

1. `vesper remote app setup` (the kit is already unpacked on this laptop: it says so).
2. `vesper remote app build` (after `vesper remote on`, or with `--host NAME.TAILNET.ts.net`).
3. On the phone: vesper's page, Settings, Install the Android app; allow installing from the browser
   when Android asks.
4. Pull down quick settings, edit, add **Capture**. Settings, Default apps, Digital assistant app:
   **vesper**.
5. Long-press the icon, **Notifications**: set the browser that shows vesper's notifications (Chrome)
   to unrestricted.

## 7. What is not known

- **Not tried on a phone**: the tile, the assistant gesture, the shortcuts, installing, and whether
  Chrome hands an address inside the installed page's scope to the installed page or opens a tab.
- **Push and battery rules**: push already goes as high priority; whether a given phone maker's
  battery rules still delay it, and whether the Notifications shortcut is enough, is measured only on
  the owner's phone.
- No golden-set entry changes: nothing here touches routing, prompts or models.
