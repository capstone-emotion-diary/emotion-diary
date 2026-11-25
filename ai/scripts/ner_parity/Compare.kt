package expo.modules.localidentity

import org.json.JSONArray
import java.io.File

fun main(args: Array<String>) {
    val rows = JSONArray(File(args[1]).readText())
    NerRuntime(File(args[0])).use { detector ->
        for (i in 0 until rows.length()) {
            val row = rows.getJSONObject(i)
            val text = row.getString("text")
            val tokens = detector.tokenizer.encode(text).map { listOf(it.id, it.start, it.end) }
            check(JSONArray(tokens).toString() == row.getJSONArray("tokens").toString()) {
                "Token IDs or code-point offsets differ for ${row.getString("id")}"
            }
            val spans = detector.detect(text).map { listOf(it["type"], it["start"], it["end"], it["surface"]) }
            check(JSONArray(spans).toString() == row.getJSONArray("spans").toString()) {
                "Detection differs for ${row.getString("id")}"
            }
        }
    }
    println("Matched token IDs, offsets and FP32 spans on ${rows.length()} inputs.")
}
