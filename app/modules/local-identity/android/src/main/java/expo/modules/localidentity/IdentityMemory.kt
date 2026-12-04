package expo.modules.localidentity

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import java.io.File

/** CAS commits target memory, counters and request snapshots in one transaction. */
class IdentityMemory(context: Context) : AutoCloseable {
    private val gate = Any()
    private val database = SQLiteDatabase.openOrCreateDatabase(
        File(context.noBackupFilesDir, "identity-memory.sqlite3"), null
    ).also { db ->
        db.enableWriteAheadLogging()
        db.execSQL("CREATE TABLE IF NOT EXISTS memory(scope TEXT PRIMARY KEY, revision INTEGER NOT NULL, state TEXT NOT NULL)")
        db.execSQL("CREATE TABLE IF NOT EXISTS vectors(scope TEXT NOT NULL, cache_key TEXT NOT NULL, vector TEXT NOT NULL, PRIMARY KEY(scope,cache_key))")
    }

    private fun scope(value: String) {
        require(Regex("[A-Za-z0-9][A-Za-z0-9_.-]{0,95}").matches(value)) { "invalid_id" }
    }

    fun read(value: String): Map<String, Any?> = synchronized(gate) {
        scope(value)
        database.rawQuery("SELECT revision,state FROM memory WHERE scope=?", arrayOf(value)).use { cursor ->
            if (cursor.moveToFirst()) mapOf("revision" to cursor.getLong(0), "state" to cursor.getString(1))
            else mapOf("revision" to 0, "state" to null)
        }
    }

    fun compareAndSwap(value: String, expected: Long, state: String): Boolean = synchronized(gate) {
        scope(value)
        require(expected >= 0 && state.toByteArray(Charsets.UTF_8).size <= 16 * 1024 * 1024) { "identity_memory_budget_exceeded" }
        database.beginTransaction()
        try {
            val current = database.rawQuery("SELECT revision FROM memory WHERE scope=?", arrayOf(value)).use { cursor ->
                if (cursor.moveToFirst()) cursor.getLong(0) else 0L
            }
            if (current != expected) false
            else {
                database.execSQL("INSERT OR REPLACE INTO memory VALUES (?,?,?)", arrayOf(value, current + 1, state))
                database.setTransactionSuccessful()
                true
            }
        } finally { database.endTransaction() }
    }

    fun vector(value: String, key: String): String? = synchronized(gate) {
        scope(value)
        database.rawQuery("SELECT vector FROM vectors WHERE scope=? AND cache_key=?", arrayOf(value, key)).use { cursor ->
            if (cursor.moveToFirst()) cursor.getString(0) else null
        }
    }

    fun cache(value: String, key: String, vector: String) = synchronized(gate) {
        scope(value)
        require(Regex("[a-f0-9]{64}").matches(key) && vector.length <= 200000) { "invalid_embedding_cache" }
        database.execSQL("INSERT OR REPLACE INTO vectors VALUES (?,?,?)", arrayOf(value, key, vector))
        database.execSQL("DELETE FROM vectors WHERE scope=? AND rowid NOT IN (SELECT rowid FROM vectors WHERE scope=? ORDER BY rowid DESC LIMIT 2048)", arrayOf(value, value))
    }

    fun erase(value: String, emptyState: String) = synchronized(gate) {
        scope(value)
        database.beginTransaction()
        try {
            database.execSQL("INSERT OR IGNORE INTO memory VALUES (?,0,?)", arrayOf(value, emptyState))
            // Preserve a monotonic revision so a write prepared before erasure cannot pass CAS.
            database.execSQL("UPDATE memory SET revision=revision+1,state=? WHERE scope=?", arrayOf(emptyState, value))
            database.execSQL("DELETE FROM vectors WHERE scope=?", arrayOf(value))
            database.setTransactionSuccessful()
        } finally { database.endTransaction() }
    }

    override fun close() = synchronized(gate) { database.close() }
}
