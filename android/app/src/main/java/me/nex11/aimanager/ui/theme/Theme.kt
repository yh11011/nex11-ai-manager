package me.nex11.aimanager.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val ForestGreen = Color(0xFF2E5945)
val ForestGreenLight = Color(0xFF386B54)
val ForestAccentDark = Color(0xFF9CD4B2)
val WarmBackgroundLight = Color(0xFFF4F5F1)
val WarmSurfaceLight = Color(0xFFFFFFFF)
val WarmSurfaceVariantLight = Color(0xFFE9ECE6)
val WarmBackgroundDark = Color(0xFF141916)
val WarmSurfaceDark = Color(0xFF1D2420)
val WarmSurfaceVariantDark = Color(0xFF28312C)

private val LightColors = lightColorScheme(
    primary = ForestGreen,
    onPrimary = Color.White,
    primaryContainer = Color(0xFFD5E8DC),
    onPrimaryContainer = Color(0xFF0E291C),
    secondary = Color(0xFF4B6356),
    onSecondary = Color.White,
    secondaryContainer = Color(0xFFCEE8D7),
    onSecondaryContainer = Color(0xFF082015),
    tertiary = Color(0xFF8A5A2B),
    background = WarmBackgroundLight,
    onBackground = Color(0xFF191C1A),
    surface = WarmSurfaceLight,
    onSurface = Color(0xFF191C1A),
    surfaceVariant = WarmSurfaceVariantLight,
    onSurfaceVariant = Color(0xFF414943),
    error = Color(0xFFBA1A1A),
    onError = Color.White
)

private val DarkColors = darkColorScheme(
    primary = ForestAccentDark,
    onPrimary = Color(0xFF063822),
    primaryContainer = ForestGreenLight,
    onPrimaryContainer = Color(0xFFD5E8DC),
    secondary = Color(0xFFB3CCBC),
    onSecondary = Color(0xFF1E3529),
    secondaryContainer = Color(0xFF344B3F),
    onSecondaryContainer = Color(0xFFCEE8D7),
    tertiary = Color(0xFFE5B887),
    background = WarmBackgroundDark,
    onBackground = Color(0xFFE1E3DF),
    surface = WarmSurfaceDark,
    onSurface = Color(0xFFE1E3DF),
    surfaceVariant = WarmSurfaceVariantDark,
    onSurfaceVariant = Color(0xFFC1C9C1),
    error = Color(0xFFFFB4AB),
    onError = Color(0xFF690005)
)

@Composable
fun AiManagerTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit
) {
    MaterialTheme(
        colorScheme = if (darkTheme) DarkColors else LightColors,
        content = content
    )
}

fun statusLabel(status: String, humanApproved: Boolean = false): String {
    if (humanApproved && status in setOf("delivered", "waiting_review")) {
        return "本人已驗收"
    }
    return when (status) {
        "waiting_input" -> "等待回覆"
        "queued" -> "等待中"
        "claimed" -> "已領取"
        "running" -> "執行中"
        "waiting_review" -> "待確認"
        "delivered" -> "待驗收"
        "failed" -> "失敗"
        "canceled" -> "已取消"
        "paused" -> "已暫停"
        else -> status
    }
}

fun statusBadgeColors(status: String, humanApproved: Boolean = false): Pair<Color, Color> {
    if (humanApproved) {
        return Color(0xFFD4EDDA) to Color(0xFF155724)
    }
    return when (status) {
        "waiting_input" -> Color(0xFFFFF3CD) to Color(0xFF856404)
        "running", "claimed" -> Color(0xFFD1ECF1) to Color(0xFF0C5460)
        "waiting_review", "delivered" -> Color(0xFFE2E3F3) to Color(0xFF383D7B)
        "failed" -> Color(0xFFF8D7DA) to Color(0xFF721C24)
        "canceled", "paused" -> Color(0xFFE2E3E5) to Color(0xFF383D41)
        else -> Color(0xFFE9ECE6) to Color(0xFF2E5945)
    }
}
