plugins {
    alias(libs.plugins.android.app)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
}

android {
    namespace = "me.nex11.aimanager"
    compileSdk = 35

    defaultConfig {
        applicationId = "me.nex11.aimanager"
        minSdk = 26
        targetSdk = 35
        versionCode = System.getenv("AI_MANAGER_VERSION_CODE")?.toIntOrNull() ?: 1
        versionName = System.getenv("AI_MANAGER_VERSION_NAME") ?: "1.0.0"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        buildConfigField("String", "DEFAULT_SERVER_URL", "\"https://nex11.me\"")
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
        unitTests.isIncludeAndroidResources = true
    }

    buildTypes {
        debug {
            isDebuggable = true
        }
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }
}

// Configuration is supplied locally; never commit Firebase project files.
val firebaseConfig = file("google-services.json")
if (firebaseConfig.exists()) {
    val config = groovy.json.JsonSlurper().parseText(firebaseConfig.readText()) as Map<*, *>
    val project = config["project_info"] as Map<*, *>
    val client = (config["client"] as List<*>).map { it as Map<*, *> }.first {
        val info = it["client_info"] as Map<*, *>
        (info["android_client_info"] as Map<*, *>)["package_name"] == "me.nex11.aimanager"
    }
    val info = client["client_info"] as Map<*, *>
    val key = (client["api_key"] as List<*>).first() as Map<*, *>
    android.defaultConfig {
        resValue("string", "google_app_id", info["mobilesdk_app_id"].toString())
        resValue("string", "gcm_defaultSenderId", project["project_number"].toString())
        resValue("string", "project_id", project["project_id"].toString())
        resValue("string", "google_api_key", key["current_key"].toString())
    }
}

dependencies {
    implementation("com.google.firebase:firebase-messaging:24.1.1")
    implementation(libs.core.ktx)
    implementation(libs.lifecycle.runtime)
    implementation(libs.lifecycle.runtime.compose)
    implementation(libs.lifecycle.viewmodel.compose)
    implementation(libs.activity.compose)

    implementation(platform(libs.compose.bom))
    implementation(libs.compose.ui)
    implementation(libs.compose.material3)
    implementation(libs.compose.ui.tooling.preview)
    implementation(libs.compose.material.icons)

    implementation(libs.navigation.compose)
    implementation(libs.security.crypto)
    implementation(libs.work.runtime)
    implementation(libs.browser)
    implementation(libs.okhttp)
    implementation(libs.coroutines.android)

    testImplementation("org.robolectric:robolectric:4.14.1")
    testImplementation(platform(libs.compose.bom))
    testImplementation("androidx.compose.ui:ui-test-junit4")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
    testImplementation(libs.junit)
    testImplementation(libs.json)
}
