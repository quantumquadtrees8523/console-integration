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
- There are no notifications: a web view can't receive them. Home Assistant's own app does.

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

Don't publish an APK as a GitHub release of this repo: HACS installs Console from the newest one.

`AppTest.kt` runs the app on an emulator against a stand-in for the site (`.github/workflows/android.yml`).
