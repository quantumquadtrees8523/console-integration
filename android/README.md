# Console for Android

The house in a window of its own, in place of a browser tab. It is a web view on Console's site with what a tab
can't do around it, so a new version of Console shows up here without a new app.

- **Signing in** is once, with Google, in the phone's own browser (Google refuses to do it inside an app). The
  browser comes back to a port open on the phone for just that, and `POST /_console/app/open` opens the house.
  It is the desktop app's sign-in: console-relay, `protocol/tunnel.md`, "One sign-in". No change to the site.
- **What opens where** is `Places.kt`: the house's pages here, Console's own site (`/_console/`) and everything
  else in the browser, which is the one signed in there.
- **Another home**: hold the app's icon, **Switch home**. The browser asks which.
- The microphone is asked for at the first tap on it, and only the house's pages get it.
- **Notifications** (below): what Console and Home Assistant tell the house's phones reaches this one.

## Notifications

The app registers with the house as Home Assistant's own app does, under a name of its own ("Console on Pixel 8"), so
nudges, automations and every `notify` action reach it (`House.kt`, `Push.kt`). The house posts each to the site,
which hands it to Firebase Cloud Messaging: console-relay, `protocol/tunnel.md`, "Notifications for Console's own
apps". A button on one tells the house; a tap opens its page. Signing out or switching home ends it on the phone. It's
the way in for an iPhone or iPad app too: only the last step, from Firebase to the phone, differs.

It needs this app to be known to the relay's Firebase project (`console-home-c4c63`): Firebase console, Project
settings, Add app, Android, package `com.quantumquadtrees.console`. Copy `mobilesdk_app_id` and `current_key` from the
`google-services.json` it gives into `google_app_id` and `google_api_key` in `res/values/firebase.xml`. Neither is a
secret. While they're empty the app has no notifications, and everything else works.

## Build

Needs JDK 17 or newer, Gradle 8.11 or newer and the Android SDK (platform 35), with `ANDROID_HOME` set.

```bash
gradle :app:testReleaseUnitTest :app:assembleRelease
```

The APK is `app/build/outputs/apk/release/`. A phone takes an update only if it's signed with the same key and has
a higher `versionCode`. The key isn't here, because this repo is public. The build reads it from
`ANDROID_KEYSTORE_PATH`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` and `ANDROID_KEY_PASSWORD`; without them
the APK is unsigned and no phone installs it. The APKs so far use `clients/android/dev.keystore` from the
private `makaan` repo, branch `frozen/native-clients`.

## Updates

The app looks for a newer version of itself when it's opened, at most once an hour, and shows **Update** only when
there is one. One tap downloads it and puts it in. Android asks once, the first time, to let Console install apps;
Android 11 and older also ask at each update. The app closes when it's done.

To give one out, raise `versionCode` and `versionName` in `app/build.gradle.kts` and merge. The `android` workflow
signs it and puts `console.apk` and `version.json` (`{"code": 2, "name": "0.2.0"}`) in this repo's one rolling
prerelease, `android`. HACS skips prereleases. Never make it a full release: HACS would install it as Console. It needs the
secrets `ANDROID_KEYSTORE_B64` (the keystore, base64), `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` and
`ANDROID_KEY_PASSWORD`; without them nothing is published.

`AppTest.kt` runs the app on an emulator against a stand-in for the site (`.github/workflows/android.yml`), and
`update_test.py` takes an installed app from one version to the next with one tap.
