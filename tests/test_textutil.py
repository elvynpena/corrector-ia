from corrector_ia.textutil import build_user_message, clean_output, preview, same_text, to_windows_newlines


def test_strips_think_block_and_preamble():
    raw = "<think>razonando...</think>\nAquí está el texto corregido:\n\nHola, ¿cómo estás?"
    assert clean_output(raw, "hola como estas") == "Hola, ¿cómo estás?"


def test_strips_code_fence_and_tags():
    assert clean_output("```\nHola mundo.\n```", "hola mundo") == "Hola mundo."
    assert clean_output("<texto>\nHola mundo.\n</texto>", "hola mundo") == "Hola mundo."


def test_strips_wrapping_quotes_only_when_original_had_none():
    assert clean_output('"Hola mundo."', "hola mundo") == "Hola mundo."
    assert clean_output("“Hola mundo.”", "hola mundo") == "Hola mundo."
    assert clean_output('"Hola", dijo.', '"hola", dijo') == '"Hola", dijo.'
    assert clean_output('"Cita."', '"cita"') == '"Cita."'


def test_keeps_outer_whitespace_of_original():
    assert clean_output("Hola mundo.", "  hola mundo\n") == "  Hola mundo.\n"
    assert clean_output("Hola.", "hola\r\n") == "Hola.\n"


def test_keeps_inner_line_breaks():
    assert clean_output("Línea uno.\n\nLínea dos.", "linea uno\n\nlinea dos") == "Línea uno.\n\nLínea dos."


def test_user_message_wraps_text():
    assert build_user_message("  hola\r\nmundo ") == "<texto>\nhola\nmundo\n</texto>"


def test_helpers():
    assert to_windows_newlines("a\nb\r\nc") == "a\r\nb\r\nc"
    assert same_text("Hola\r\n", "Hola")
    assert preview("uno   dos\ntres", 40) == "uno dos tres"
    assert preview("x" * 50, 10) == "x" * 9 + "…"
