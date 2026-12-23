"""Formateador de Markdown (Cline) a HTML de Telegram y particion segura (NAYF-69).

Solo biblioteca estandar de Python. Convierte Markdown comun (encabezados, cercas de codigo,
codigo inline, enlaces, tablas, listas, reglas horizontales y enfasis) a HTML compatible con
`parse_mode="HTML"` de la Bot API de Telegram, y parte mensajes largos manteniendo el limite por
parte y el balanceo de etiquetas HTML dentro de cada trozo.
"""

from __future__ import annotations

import html
import re

MAX_DEFECTO = 3900
TOPE_TELEGRAM_HTML = 4000
PARTES_MAXIMAS_DEFECTO = 5
MARCA_TRUNCADO_DEFECTO = "…[truncado]"
SEPARADOR_HORIZONTAL = "──────────"

_RE_CERCA_APERTURA = re.compile(r"^\s*```(.*)$")
_RE_CERCA_CIERRE = re.compile(r"^\s*```\s*$")
_RE_ENCABEZADO = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_RE_REGLA_HORIZ = re.compile(r"^\s*(?:-\s*-\s*-+|_\s*_\s*_+|\*\s*\*\s*\*+)\s*$")
_RE_CELDA_SEP = re.compile(r"^:?-{1,}:?$")
_RE_SUBITEM = re.compile(r"^(?:[ \t]{2,}|\t)[-*+]\s+(.+)$")
_RE_ITEM = re.compile(r"^[-*+]\s+(.+)$")
_RE_LISTA_NUM = re.compile(r"^(\s*\d+[.)])\s+(.+)$")
_PATRONES_ENFASIS = (
    ("bi", re.compile(r"(?<!\*)\*\*\*(?![\s*])(.+?)(?<![\s*])\*\*\*(?!\*)")),
    ("b", re.compile(r"(?<!\*)\*\*(?![\s*])(.+?)(?<![\s*])\*\*(?!\*)")),
    ("b", re.compile(r"(?<!\w)__(?![\s_])(.+?)(?<![\s_])__(?!\w)")),
    ("s", re.compile(r"~~(?![\s~])(.+?)(?<![\s~])~~")),
    ("i", re.compile(r"(?<!\*)\*(?![\s*])(.+?)(?<![\s*])\*(?!\*)")),
)
_RE_TOKEN_HTML = re.compile(
    r"<(pre|code|b|i|s|a)(?:\s+[^>]*)?>|</(pre|code|b|i|s|a)>|"
    r"&(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);|\n| |.",
    re.DOTALL,
)
_RE_ETIQUETA_HTML = re.compile(r"<[^>]+>")


def _sentinel_libre(texto: str) -> str:
    """Elige un caracter privado ausente en `texto` para marcadores temporales."""
    return next((chr(c) for c in range(0xE000, 0xF900) if chr(c) not in texto), "\uf8ff")


def _formatear_enfasis(texto: str) -> str:
    """Aplica `**`, `__`, `*`, `~~` sobre texto ya escapado y con tokens protegidos."""
    if not texto:
        return ""
    mejor, mejor_tipo = None, None
    for tipo, patron in _PATRONES_ENFASIS:
        coinc = patron.search(texto)
        if coinc is not None and (mejor is None or coinc.start() < mejor.start()):
            mejor, mejor_tipo = coinc, tipo
    if mejor is None:
        return texto
    centro = _formatear_enfasis(mejor.group(1))
    envuelto = f"<b><i>{centro}</i></b>" if mejor_tipo == "bi" else f"<{mejor_tipo}>{centro}</{mejor_tipo}>"
    return f"{texto[:mejor.start()]}{envuelto}{_formatear_enfasis(texto[mejor.end():])}"


def _quitar_negrita_redundante(html_texto: str) -> str:
    return html_texto.replace("<b>", "").replace("</b>", "")


def _limpiar_etiqueta_no_http(etiqueta: str) -> str:
    """Quita backticks exteriores si `[`x`](file:///...)` ya venia envuelto en codigo."""
    limpia = etiqueta.strip()
    if len(limpia) >= 2 and limpia.startswith("`") and limpia.endswith("`"):
        sin_bt = limpia.strip("`").strip()
        if sin_bt:
            return sin_bt
    return etiqueta


def _buscar_cierre_inline(texto: str, inicio: int, abrir: str, cerrar: str) -> int:
    """Busca delimitador de cierre respetando escapes y spans de backticks."""
    n, i, prof = len(texto), inicio, 1
    while i < n:
        ch = texto[i]
        if abrir == "" and ch == "`":
            fin = i
            while fin < n and texto[fin] == "`":
                fin += 1
            pos = texto.find("`" * (fin - i), fin)
            i = (pos + (fin - i)) if pos != -1 else fin
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if abrir and ch == abrir:
            prof += 1
        elif ch == cerrar:
            prof -= 1
            if prof == 0:
                return i
        elif abrir == "" and ch == "[":
            return -1
        i += 1
    return -1


def _buscar_fin_backticks(texto: str, inicio: int, largo: int) -> int:
    """Busca el cierre exacto de un span inline de `largo` backticks."""
    n, pos = len(texto), inicio
    marca = "`" * largo
    while True:
        idx = texto.find(marca, pos)
        if idx == -1:
            return -1
        antes_ok = idx == 0 or texto[idx - 1] != "`"
        despues_ok = idx + largo >= n or texto[idx + largo] != "`"
        if antes_ok and despues_ok:
            return idx
        pos = idx + 1


def _inline_a_html(texto: str, permitir_enlaces: bool = True) -> str:
    """Convierte Markdown inline (codigo, enlaces, enfasis) a HTML de Telegram."""
    if not texto:
        return ""
    sent = _sentinel_libre(texto)
    tokens: list[str] = []
    salida: list[str] = []
    n, i = len(texto), 0

    def _guardar(valor_html: str) -> None:
        tokens.append(valor_html)
        salida.append(f"{sent}{len(tokens) - 1}{sent}")

    while i < n:
        ch = texto[i]
        if ch == "`":
            fin = i
            while fin < n and texto[fin] == "`":
                fin += 1
            k = fin - i
            encontrado = _buscar_fin_backticks(texto, fin, k)
            if encontrado != -1:
                contenido = texto[fin:encontrado]
                if k > 1 and contenido.startswith(" ") and contenido.endswith(" ") and contenido.strip():
                    contenido = contenido[1:-1]
                _guardar(f"<code>{html.escape(contenido, quote=False)}</code>")
                i = encontrado + k
                continue
            salida.append(texto[i:fin])
            i = fin
            continue

        if permitir_enlaces and ch == "[":
            cierre_c = _buscar_cierre_inline(texto, i + 1, "", "]")
            if cierre_c != -1 and cierre_c + 1 < n and texto[cierre_c + 1] == "(":
                cierre_p = _buscar_cierre_inline(texto, cierre_c + 2, "(", ")")
                if cierre_p != -1:
                    etiqueta = texto[i + 1 : cierre_c]
                    url = texto[cierre_c + 2 : cierre_p].strip()
                    if etiqueta and url:
                        if url.lower().startswith(("http://", "https://")):
                            href = html.escape(url, quote=True)
                            et_html = _inline_a_html(etiqueta, permitir_enlaces=False)
                            _guardar(f'<a href="{href}">{et_html}</a>')
                        else:
                            limpia = _limpiar_etiqueta_no_http(etiqueta)
                            _guardar(f"<code>{html.escape(limpia, quote=False)}</code>")
                        i = cierre_p + 1
                        continue
        salida.append(ch)
        i += 1

    escapado = html.escape("".join(salida), quote=False)
    con_enfasis = _formatear_enfasis(escapado)
    if not tokens:
        return con_enfasis
    return re.sub(re.escape(sent) + r"(\d+)" + re.escape(sent), lambda m: tokens[int(m.group(1))], con_enfasis)


def _dividir_celdas_tabla(linea: str) -> list[str]:
    """Divide una fila de tabla Markdown respetando `\\|` y backticks."""
    s = linea.strip()
    celdas, actual, en_bt, i, n = [], [], False, 0, len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n and s[i + 1] == "|":
            actual.append("|")
            i += 2
            continue
        if ch == "`":
            en_bt = not en_bt
        elif ch == "|" and not en_bt:
            celdas.append("".join(actual).strip())
            actual = []
            i += 1
            continue
        actual.append(ch)
        i += 1
    celdas.append("".join(actual).strip())
    if s.startswith("|") and celdas:
        celdas = celdas[1:]
    if s.endswith("|") and not s.endswith("\\|") and celdas:
        celdas = celdas[:-1]
    return celdas


def _es_separador_tabla(linea: str) -> bool:
    """True si `linea` es la fila separadora `| :--- | :--- |` de una tabla."""
    if "|" not in linea:
        return False
    celdas = _dividir_celdas_tabla(linea)
    return bool(celdas) and all(_RE_CELDA_SEP.match(c) for c in celdas)


def _formatear_tabla(encabezados: list[str], filas: list[list[str]]) -> list[str]:
    """Convierte una tabla Markdown a bloques moviles en HTML."""
    bloques: list[str] = []
    for fila in filas:
        lineas_fila: list[str] = []
        primera = fila[0].strip() if fila else ""
        if primera:
            lineas_fila.append(f"<b>{_quitar_negrita_redundante(_inline_a_html(primera))}</b>")
        for idx in range(1, len(fila)):
            valor = fila[idx].strip()
            if not valor:
                continue
            valor_html = _inline_a_html(valor)
            nombre_col = encabezados[idx].strip() if idx < len(encabezados) else ""
            if nombre_col:
                col_html = _quitar_negrita_redundante(_inline_a_html(nombre_col))
                lineas_fila.append(f"• <b>{col_html}</b>: {valor_html}")
            else:
                lineas_fila.append(f"• {valor_html}")
        if lineas_fila:
            bloques.append("\n".join(lineas_fila))
    if not bloques and encabezados:
        titulos = [f"<b>{_quitar_negrita_redundante(_inline_a_html(h))}</b>" for h in encabezados if h.strip()]
        return [" | ".join(titulos)] if titulos else []
    return ["\n\n".join(bloques)] if bloques else []


def _es_cerca_apertura(linea: str) -> bool:
    coinc = _RE_CERCA_APERTURA.match(linea)
    return coinc is not None and "```" not in coinc.group(1)


def markdown_a_html_telegram(texto: str | None) -> str:
    """Convierte Markdown generado por Cline a HTML seguro para Telegram."""
    if texto is None:
        return ""
    normalizado = str(texto).replace("\r\n", "\n").replace("\r", "\n")
    if not normalizado:
        return ""
    lineas, salida = normalizado.split("\n"), []
    i, n = 0, len(lineas)

    while i < n:
        linea = lineas[i]
        if _es_cerca_apertura(linea):
            cuerpo, i = [], i + 1
            while i < n and not _RE_CERCA_CIERRE.match(lineas[i]):
                cuerpo.append(lineas[i])
                i += 1
            if i < n and _RE_CERCA_CIERRE.match(lineas[i]):
                i += 1
            salida.append(f"<pre><code>{html.escape(chr(10).join(cuerpo), quote=False)}</code></pre>")
            continue
        if "|" in linea and i + 1 < n and _es_separador_tabla(lineas[i + 1]):
            encabezados, i, filas = _dividir_celdas_tabla(linea), i + 2, []
            while i < n:
                cand = lineas[i]
                if not cand.strip() or "|" not in cand or _es_cerca_apertura(cand):
                    break
                if _RE_ENCABEZADO.match(cand) or _RE_REGLA_HORIZ.match(cand):
                    break
                filas.append(_dividir_celdas_tabla(cand))
                i += 1
            salida.extend(_formatear_tabla(encabezados, filas))
            continue
        if _RE_REGLA_HORIZ.match(linea):
            salida.append(SEPARADOR_HORIZONTAL)
        elif m := _RE_ENCABEZADO.match(linea):
            salida.append(f"<b>{_quitar_negrita_redundante(_inline_a_html(m.group(2).strip()))}</b>")
        elif m := _RE_SUBITEM.match(linea):
            salida.append(f"  ◦ {_inline_a_html(m.group(1))}")
        elif m := _RE_ITEM.match(linea):
            salida.append(f"• {_inline_a_html(m.group(1))}")
        elif m := _RE_LISTA_NUM.match(linea):
            salida.append(f"{m.group(1)} {_inline_a_html(m.group(2))}")
        else:
            salida.append(_inline_a_html(linea))
        i += 1
    return "\n".join(salida)


def _entero_positivo(valor, defecto: int) -> int:
    if valor is None or isinstance(valor, bool):
        return int(defecto)
    try:
        num = int(valor)
    except (TypeError, ValueError, OverflowError):
        return int(defecto)
    return num if num > 0 else int(defecto)


def _tokenizar_html(html_texto: str) -> list[tuple[str, str, str | None]]:
    """Divide HTML en tokens atomicos (etiquetas, entidades, saltos, espacios, chars)."""
    tokens = []
    for m in _RE_TOKEN_HTML.finditer(html_texto):
        tok = m.group(0)
        if m.group(1):
            tokens.append(("open", tok, m.group(1)))
        elif m.group(2):
            tokens.append(("close", tok, m.group(2)))
        elif tok.startswith("&") and tok.endswith(";") and len(tok) > 2:
            tokens.append(("entity", tok, None))
        elif tok == "\n":
            tokens.append(("nl", tok, None))
        elif tok == " ":
            tokens.append(("space", tok, None))
        else:
            tokens.append(("char", tok, None))
    return tokens


def _cerrar_pila(pila: list[tuple[str, str]]) -> str:
    return "".join(f"</{nombre}>" for nombre, _ in reversed(pila))


def _abrir_pila(pila: list[tuple[str, str]]) -> str:
    return "".join(etiqueta for _, etiqueta in pila)


def _aplicar_token_pila(pila: list[tuple[str, str]], tok: tuple[str, str, str | None]) -> None:
    tipo, texto, nombre = tok
    if tipo == "open" and nombre:
        pila.append((nombre, texto))
    elif tipo == "close" and nombre:
        for k in range(len(pila) - 1, -1, -1):
            if pila[k][0] == nombre:
                del pila[k:]
                break


def _recortar_pila(pila: list[tuple[str, str]], presupuesto: int) -> list[tuple[str, str]]:
    actual = list(pila)
    while actual and len(_abrir_pila(actual)) + len(_cerrar_pila(actual)) >= presupuesto:
        actual.pop(0)
    return actual


def _elegir_corte(tokens, inicio: int, pila_inicial, presupuesto: int):
    """Encuentra el mejor punto de corte <= `presupuesto` desde `inicio`."""
    pila_base = _recortar_pila(pila_inicial, presupuesto)
    prefijo_len = len(_abrir_pila(pila_base))
    pila, cuerpo_len, n = list(pila_base), 0, len(tokens)
    mejores: dict[int, tuple[int, list[tuple[str, str]]]] = {}
    llego_al_final = True

    for j in range(inicio, n):
        tok = tokens[j]
        tipo, texto, nombre = tok
        pila_sig = list(pila)
        _aplicar_token_pila(pila_sig, tok)
        if prefijo_len + cuerpo_len + len(texto) + len(_cerrar_pila(pila_sig)) > presupuesto:
            llego_al_final = False
            break
        pila = pila_sig
        cuerpo_len += len(texto)
        if tipo == "open":
            continue
        en_pre = any(n_tag == "pre" for n_tag, _ in pila)
        sig_idx, snap = j + 1, list(pila)
        es_fin_bloque = not pila and (
            (tipo == "nl" and j > inicio and tokens[j - 1][0] == "nl")
            or (tipo == "close" and nombre == "pre")
        )
        if es_fin_bloque and cuerpo_len >= presupuesto // 2:
            mejores[4] = (sig_idx, snap)
        elif tipo == "nl" and ((en_pre and cuerpo_len >= presupuesto // 3) or cuerpo_len >= presupuesto // 2):
            mejores[3] = (sig_idx, snap)
        elif tipo == "space" and not en_pre:
            mejores[2] = (sig_idx, snap)
        mejores[1] = (sig_idx, snap)

    if llego_al_final:
        return (n, list(pila), True)
    for nivel in (4, 3, 2, 1):
        if nivel in mejores and mejores[nivel][0] > inicio:
            return (*mejores[nivel], False)
    fin = min(n, inicio + 1)
    pila_min = list(pila_base)
    if inicio < n:
        _aplicar_token_pila(pila_min, tokens[inicio])
    return (fin, pila_min, fin == n)


def partir_markdown_para_telegram(
    texto: str | None,
    maximo: int = MAX_DEFECTO,
    partes_maximas: int = PARTES_MAXIMAS_DEFECTO,
    marca_truncado: str = MARCA_TRUNCADO_DEFECTO,
) -> list[str]:
    """Convierte Markdown ya redactado a partes HTML <= `maximo` (<= 4000), balanceadas."""
    crudo = ("" if texto is None else str(texto)).strip()
    if not crudo:
        return []
    maximo = min(_entero_positivo(maximo, MAX_DEFECTO), TOPE_TELEGRAM_HTML)
    partes_maximas = _entero_positivo(partes_maximas, PARTES_MAXIMAS_DEFECTO)
    marca = str(marca_truncado or "")

    html_completo = markdown_a_html_telegram(crudo)
    if not html_completo:
        return []
    if len(html_completo) <= maximo:
        return [html_completo]

    reserva = 0 if partes_maximas == 1 else len(f"{partes_maximas}/{partes_maximas} ")
    presupuesto = max(len(marca) + 1, maximo - reserva)
    tokens = _tokenizar_html(html_completo)
    segmentos, idx, pila_actual, n = [], 0, [], len(tokens)

    while idx < n:
        pila_ini = _recortar_pila(pila_actual, presupuesto)
        fin, pila_fin, es_final = _elegir_corte(tokens, idx, pila_ini, presupuesto)
        segmentos.append((idx, fin, pila_ini, pila_fin))
        if es_final or fin >= n:
            break
        idx = fin
        while idx < n and tokens[idx][0] == "nl":
            idx += 1
        pila_actual = pila_fin

    truncado = len(segmentos) > partes_maximas
    if truncado:
        segmentos = segmentos[:partes_maximas]
        ult_ini, _, ult_pila_ini, _ = segmentos[-1]
        presup_marca = max(1, presupuesto - len(marca))
        ult_pila_ini = _recortar_pila(ult_pila_ini, presup_marca)
        fin_m, pila_m, _ = _elegir_corte(tokens, ult_ini, ult_pila_ini, presup_marca)
        cuerpo_m = "".join(tok[1] for tok in tokens[ult_ini:fin_m]).rstrip()
        ultima_html = f"{_abrir_pila(ult_pila_ini)}{cuerpo_m}{_cerrar_pila(pila_m)}{marca}"
        partes = [
            f"{_abrir_pila(p_i)}{''.join(t[1] for t in tokens[a:b]).rstrip(chr(10))}{_cerrar_pila(p_f)}"
            for a, b, p_i, p_f in segmentos[:-1]
        ] + [ultima_html]
    else:
        partes = [
            f"{_abrir_pila(p_i)}{''.join(t[1] for t in tokens[a:b]).rstrip(chr(10))}{_cerrar_pila(p_f)}"
            for a, b, p_i, p_f in segmentos
        ]

    if len(partes) > 1:
        total = len(partes)
        partes = [f"{indice}/{total} {parte}" for indice, parte in enumerate(partes, 1)]
    return partes


def html_a_texto_plano(html_texto: str | None) -> str:
    """Convierte HTML de Telegram en texto plano (elimina etiquetas y desescapa entidades)."""
    if html_texto is None:
        return ""
    texto = re.sub(r"<br\s*/?>", "\n", str(html_texto), flags=re.IGNORECASE)
    return html.unescape(_RE_ETIQUETA_HTML.sub("", texto))
