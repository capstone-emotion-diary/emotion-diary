package expo.modules.localidentity

/** The pinned KoELECTRA tokenizer uses case-sensitive BERT pre-tokenization and greedy WordPiece.
 * Offsets in both the input and the output count Unicode code points, including skipped characters. */
internal class NerTokenizer(private val vocab: Map<String, Int>) {
    data class Token(val id: Int, val start: Int, val end: Int)
    val cls = vocab.getValue("[CLS]")
    val sep = vocab.getValue("[SEP]")
    private val unknown = vocab.getValue("[UNK]")
    private val special = listOf("[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]")
    private val punctuation = setOf(
        Character.CONNECTOR_PUNCTUATION.toInt(), Character.DASH_PUNCTUATION.toInt(),
        Character.START_PUNCTUATION.toInt(), Character.END_PUNCTUATION.toInt(),
        Character.INITIAL_QUOTE_PUNCTUATION.toInt(), Character.FINAL_QUOTE_PUNCTUATION.toInt(),
        Character.OTHER_PUNCTUATION.toInt()
    )

    private fun standalone(cp: Int): Boolean =
        cp in 33..47 || cp in 58..64 || cp in 91..96 || cp in 123..126 ||
            Character.getType(cp) in punctuation ||
            cp in 0x4e00..0x9fff || cp in 0x3400..0x4dbf || cp in 0x20000..0x2a6df ||
            cp in 0x2a700..0x2b73f || cp in 0x2b740..0x2b81f || cp in 0x2b920..0x2ceaf ||
            cp in 0xf900..0xfaff || cp in 0x2f800..0x2fa1f

    fun encode(text: String, offset: Int = 0): List<Token> {
        val pieces = ArrayList<Token>()
        val word = ArrayList<Int>()
        val indices = ArrayList<Int>()
        fun flush() {
            if (word.isEmpty()) return
            val characters = word.toIntArray()
            val firstPiece = pieces.size
            var pos = 0
            if (characters.size <= 100) {
                while (pos < characters.size) {
                    var end = characters.size
                    var id: Int? = null
                    while (end > pos) {
                        val term = String(characters, pos, end - pos)
                        id = vocab[if (pos == 0) term else "##" + term]
                        if (id != null) break
                        end--
                    }
                    if (id == null) break
                    pieces.add(Token(id, indices[pos], indices[end - 1] + 1))
                    pos = end
                }
            }
            if (pos < characters.size) {
                pieces.subList(firstPiece, pieces.size).clear()
                pieces.add(Token(unknown, indices.first(), indices.last() + 1))
            }
            word.clear()
            indices.clear()
        }
        var utf16 = 0
        var index = offset
        while (utf16 < text.length) {
            val cp = text.codePointAt(utf16)
            val added = if (cp == 91) special.firstOrNull { text.startsWith(it, utf16) } else null
            if (added != null) {
                flush()
                pieces.add(Token(vocab.getValue(added), index, index + added.length))
                index += added.length
                utf16 += added.length
                continue
            }
            val type = Character.getType(cp)
            when {
                cp == 9 || cp == 10 || cp == 13 -> flush()
                cp == 0xfffd || type == Character.CONTROL.toInt() ||
                    type == Character.FORMAT.toInt() || type == Character.PRIVATE_USE.toInt() -> Unit
                Character.isWhitespace(cp) || Character.isSpaceChar(cp) -> flush()
                else -> {
                    val separate = standalone(cp)
                    if (separate) flush()
                    word.add(cp)
                    indices.add(index)
                    if (separate) flush()
                }
            }
            utf16 += Character.charCount(cp)
            index++
        }
        flush()
        return pieces
    }
}
