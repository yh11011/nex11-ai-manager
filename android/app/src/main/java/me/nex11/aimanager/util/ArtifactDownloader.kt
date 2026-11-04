package me.nex11.aimanager.util

import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import me.nex11.aimanager.data.AiManagerApi
import okhttp3.Request
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.security.MessageDigest

data class DownloadedArtifact(
    val file: File,
    val filename: String,
    val sha256: String,
    val sizeBytes: Long,
    val savedToDownloads: Boolean
)

object ArtifactDownloader {

    suspend fun downloadFile(
        context: Context,
        api: AiManagerApi,
        url: String,
        filename: String,
        expectedSha256: String? = null,
        onProgress: (Float) -> Unit = {}
    ): DownloadedArtifact = withContext(Dispatchers.IO) {
        val safeName = filename.replace(Regex("""[^A-Za-z0-9._-]"""), "_").ifBlank { "artifact.bin" }
        val dir = File(context.cacheDir, "artifacts").apply { mkdirs() }
        val tempFile = File(dir, "$safeName.tmp")
        val targetFile = File(dir, safeName)

        val request = Request.Builder().url(url).get().build()
        api.httpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("下載失敗 (HTTP ${response.code})")
            }
            val body = response.body ?: throw IOException("伺服器未回傳檔案內容")
            val total = body.contentLength()
            val headerSha = response.header("X-Checksum-SHA256")
            val verifySha = expectedSha256?.takeIf { it.isNotBlank() } ?: headerSha

            val digest = MessageDigest.getInstance("SHA-256")
            var downloaded = 0L

            body.byteStream().use { input ->
                FileOutputStream(tempFile).use { output ->
                    val buffer = ByteArray(32 * 1024)
                    while (true) {
                        val read = input.read(buffer)
                        if (read == -1) break
                        output.write(buffer, 0, read)
                        digest.update(buffer, 0, read)
                        downloaded += read
                        if (total > 0) {
                            onProgress((downloaded.toFloat() / total.toFloat()).coerceIn(0f, 1f))
                        }
                    }
                }
            }

            val actualSha = digest.digest().joinToString("") { "%02x".format(it) }
            if (!verifySha.isNullOrBlank() && !actualSha.equals(verifySha, ignoreCase = true)) {
                tempFile.delete()
                throw IOException("檔案 SHA-256 校驗不符")
            }

            if (targetFile.exists()) targetFile.delete()
            tempFile.renameTo(targetFile)

            val savedToPublic = saveCopyToMediaStoreDownloads(context, targetFile, safeName)
            onProgress(1f)
            DownloadedArtifact(
                file = targetFile,
                filename = safeName,
                sha256 = actualSha,
                sizeBytes = downloaded,
                savedToDownloads = savedToPublic
            )
        }
    }

    private fun saveCopyToMediaStoreDownloads(context: Context, source: File, filename: String): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return false
        return try {
            val resolver = context.contentResolver
            val mime = if (filename.endsWith(".apk", ignoreCase = true)) {
                "application/vnd.android.package-archive"
            } else {
                "application/octet-stream"
            }
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, filename)
                put(MediaStore.Downloads.MIME_TYPE, mime)
                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/AI-Manager")
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: return false
            resolver.openOutputStream(uri)?.use { out ->
                source.inputStream().use { input -> input.copyTo(out) }
            }
            values.clear()
            values.put(MediaStore.Downloads.IS_PENDING, 0)
            resolver.update(uri, values, null, null)
            true
        } catch (_: Exception) {
            false
        }
    }

    fun openOrInstallArtifact(context: Context, artifact: DownloadedArtifact) {
        val uri = FileProvider.getUriForFile(
            context,
            "${context.packageName}.fileprovider",
            artifact.file
        )
        val isApk = artifact.filename.endsWith(".apk", ignoreCase = true)
        val mime = if (isApk) {
            "application/vnd.android.package-archive"
        } else {
            "*/*"
        }
        val intent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, mime)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        context.startActivity(Intent.createChooser(intent, "開啟 ${artifact.filename}").apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        })
    }
}
