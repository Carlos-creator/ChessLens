plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    buildFeatures { buildConfig = true }
    namespace = "com.chesslens.app"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.chesslens.app"
        minSdk = 26
        targetSdk = 34
        versionCode = 10
        versionName = "3.2.5"
    }
    // Un APK por arquitectura: arm64 para telÃƒÂ©fonos, x86_64 para el emulador.
    splits { abi { isEnable = true; reset(); include("arm64-v8a", "x86_64"); isUniversalApk = false } }

    signingConfigs {
        // Firma de "debug" para poder instalar el APK directamente (no es para Play Store).
        getByName("debug")
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    packaging { jniLibs { useLegacyPackaging = true } } // Stockfish se ejecuta desde nativeLibraryDir
    androidResources { noCompress += "onnx" }
    testOptions { unitTests.isReturnDefaultValues = true }
}

dependencies {
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
    implementation("androidx.core:core:1.13.1")
    implementation("com.microsoft.onnxruntime:onnxruntime-android:1.19.2")
    testImplementation("junit:junit:4.13.2")
}
