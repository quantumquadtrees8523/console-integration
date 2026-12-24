plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val site = (findProperty("site") as String?) ?: "https://console-home.fly.dev"

android {
    namespace = "com.quantumquadtrees.console"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.quantumquadtrees.console"
        minSdk = 29
        targetSdk = 35
        versionCode = 1 // one more with every APK that is given out, or a phone won't take it as an update
        versionName = "0.1.0"
        buildConfigField("String", "SITE", "\"$site\"")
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
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test.uiautomator:uiautomator:2.3.0")
    androidTestImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
}
