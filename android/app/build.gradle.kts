plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Where the newest APK and its version.json are: one rolling prerelease, which HACS doesn't look at.
val updates = (findProperty("updates") as String?)
    ?: "https://github.com/quantumquadtrees8523/console-integration/releases/download/android"
val site = (findProperty("site") as String?) ?: "https://console-home.fly.dev"

android {
    namespace = "com.quantumquadtrees.console"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.quantumquadtrees.console"
        minSdk = 29
        targetSdk = 35
        // One more with every change: a merge to main then publishes it, and phones offer it (Updates.kt).
        versionCode = (findProperty("code") as String?)?.toInt() ?: 3
        versionName = "0.3.0"
        buildConfigField("String", "SITE", "\"$site\"")
        buildConfigField("String", "UPDATES", "\"$updates\"")
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    // A phone only takes an update signed with the key of what it has. The key is never in this repo.
    val keystore = System.getenv("ANDROID_KEYSTORE_PATH").orEmpty()
    if (keystore.isNotEmpty()) {
        signingConfigs.create("release") {
            storeFile = file(keystore)
            storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
            keyAlias = System.getenv("ANDROID_KEY_ALIAS")
            keyPassword = System.getenv("ANDROID_KEY_PASSWORD")
        }
    }
    buildTypes {
        release { signingConfig = signingConfigs.findByName("release") }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { buildConfig = true }
}

dependencies {
    implementation("com.google.firebase:firebase-messaging:26.0.3") // the one library: push has no other way in
    implementation("com.google.firebase:firebase-installations:20.0.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test.uiautomator:uiautomator:2.3.0")
    androidTestImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
}
