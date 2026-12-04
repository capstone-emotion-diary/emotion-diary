package expo.modules.localidentity

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import expo.modules.kotlin.activityresult.AppContextActivityResultContract
import java.io.ByteArrayOutputStream
import java.io.InputStream

internal class RecoveryDocument : AppContextActivityResultContract<String, Uri?> {
    override fun createIntent(context: Context, input: String): Intent {
        val export = input == "export"
        return Intent(if (export) Intent.ACTION_CREATE_DOCUMENT else Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = if (export) "application/octet-stream" else "*/*"
            if (export) putExtra(Intent.EXTRA_TITLE, "마음일기-대응표.edreg")
        }
    }

    override fun parseResult(input: String, resultCode: Int, intent: Intent?): Uri? =
        if (resultCode == Activity.RESULT_OK) intent?.data?.takeIf { it.scheme == "content" } else null

    companion object {
        fun readBounded(input: InputStream): ByteArray {
            val result = ByteArrayOutputStream()
            val buffer = ByteArray(8192)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) return result.toByteArray()
                require(result.size() + count <= RecoveryCipher.MAX_FILE) { "invalid_backup_size" }
                result.write(buffer, 0, count)
            }
        }
    }
}
